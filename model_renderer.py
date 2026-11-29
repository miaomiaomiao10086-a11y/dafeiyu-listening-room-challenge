"""Render the room's original Tripo 002 GLB into transparent Qt widget frames."""
import atexit
from collections import OrderedDict
import ctypes
import json
import math
import os
from pathlib import Path
import struct

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize
from PySide6.QtGui import (
    QGuiApplication, QImageReader, QMatrix4x4, QOffscreenSurface, QOpenGLContext,
    QPixmap, QSurfaceFormat, QVector3D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram,
    QOpenGLTexture, QOpenGLVertexArrayObject,
)


MODEL_NAME = "dafeiyu-002.glb"
FRAME_SIZE = 512
VERTEX_SHADER = """#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 texcoord;
uniform mat4 view;
uniform mat4 projection;
out vec3 N;
out vec3 P;
out vec2 uv;
void main() {
    P = (view * vec4(position, 1.0)).xyz;
    N = mat3(view) * normal;
    uv = texcoord;
    gl_Position = projection * vec4(P, 1.0);
}
"""
FRAGMENT_SHADER = """#version 330 core
in vec3 N;
in vec3 P;
in vec2 uv;
uniform sampler2D pigment;
uniform sampler2D surfaceMap;
uniform sampler2D normalMap;
out vec4 color;
void main() {
    vec3 n = normalize(N);
    vec3 dx = dFdx(P), dy = dFdy(P);
    vec2 sx = dFdx(uv), sy = dFdy(uv);
    vec3 t = cross(dy,n)*sx.x + cross(n,dx)*sy.x;
    vec3 b = cross(dy,n)*sx.y + cross(n,dx)*sy.y;
    float scale = max(dot(t,t),dot(b,b));
    if (scale > 1.e-18) {
        vec3 detail = texture(normalMap, uv).xyz * 2.0 - 1.0;
        vec3 mapped = normalize(mat3(t*inversesqrt(scale),b*inversesqrt(scale),n)*detail);
        n = normalize(mix(n,mapped,0.55));
    }
    vec3 key = normalize(vec3(-0.38,0.60,0.85));
    vec3 fill = normalize(vec3(0.6,0.05,0.72));
    vec3 base = pow(texture(pigment,uv).rgb,vec3(2.2));
    vec3 mr = texture(surfaceMap,uv).rgb;
    float diffuse = 0.67 + 0.48*max(dot(n,key),0.0) + 0.15*max(dot(n,fill),0.0);
    float gloss = pow(max(dot(n,normalize(key+vec3(0,0,1))),0.0),mix(75.0,10.0,mr.g));
    vec3 result = base*diffuse + (0.012+0.05*mr.b)*gloss;
    color = vec4(pow(clamp(result,0.0,1.0),vec3(1.0/2.2)),1.0);
}
"""


def _read_glb(path):
    with path.open("rb") as stream:
        header = stream.read(20)
        magic, version, length, size, kind = struct.unpack("<4sIII4s", header)
        if (magic, version, kind) != (b"glTF", 2, b"JSON") or length != path.stat().st_size:
            raise ValueError("模型文件格式不匹配。")
        document = json.loads(stream.read(size))
        size, kind = struct.unpack("<I4s", stream.read(8))
        binary = stream.read(size)
        if kind != b"BIN\x00" or len(binary) != size:
            raise ValueError("模型数据不完整。")
    return document, binary


class MeshRenderer:
    def __init__(self, root):
        self.folder = Path(root) / "model"
        self.context = None
        self.surface = None
        self.program = self.vao = self.fbo = None
        self.buffers = []
        self.textures = []
        self.cache = OrderedDict()
        self.reason = ""
        self.backend = "fallback"
        if os.environ.get("DAFEIYU_MODEL_BACKEND") == "fallback":
            return
        try:
            self._setup_context()
            self._upload()
            self.backend = "opengl"
        except (RuntimeError, OSError, ValueError, KeyError, IndexError, struct.error) as exc:
            self.reason = str(exc)
            self.close()

    def _setup_context(self):
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        self.context = QOpenGLContext()
        self.context.setFormat(fmt)
        if not self.context.create() or self.context.format().version() < (3, 3):
            raise RuntimeError("OpenGL 3.3 不可用")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.surface.isValid() or not self.context.makeCurrent(self.surface):
            raise RuntimeError("无法创建三维绘图表面")
        # The Qt Python binding rejects the null element-buffer offset.
        address = self.context.getProcAddress(b"glDrawElements")
        if not address:
            raise RuntimeError("无法读取网格绘制函数")
        calling = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
        self.draw_elements = calling(None, ctypes.c_uint, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p)(int(address))

    def _upload(self):
        doc, binary = _read_glb(self.folder / MODEL_NAME)
        prim = doc["meshes"][0]["primitives"][0]
        views = doc["bufferViews"]

        def data(view):
            start = view.get("byteOffset", 0)
            return binary[start:start + view["byteLength"]]

        self.program = QOpenGLShaderProgram()
        for kind, shader in ((QOpenGLShader.Vertex, VERTEX_SHADER), (QOpenGLShader.Fragment, FRAGMENT_SHADER)):
            if not self.program.addShaderFromSourceCode(kind, shader):
                raise RuntimeError(self.program.log())
        if not self.program.link() or not self.program.bind():
            raise RuntimeError(self.program.log())
        self.vao = QOpenGLVertexArrayObject()
        if not self.vao.create():
            raise RuntimeError("无法创建模型顶点数组")
        self.vao.bind()

        def upload(index, buffer_type):
            accessor = doc["accessors"][index]
            view = views[accessor["bufferView"]]
            blob = data(view)
            buf = QOpenGLBuffer(buffer_type)
            if not buf.create() or not buf.bind():
                raise RuntimeError("无法创建模型缓冲区")
            buf.allocate(blob, len(blob))
            self.buffers.append(buf)
            return accessor, view

        for i,(attribute,width) in enumerate((("POSITION",3),("NORMAL",3),("TEXCOORD_0",2))):
            acc, view = upload(prim["attributes"][attribute], QOpenGLBuffer.VertexBuffer)
            self.program.enableAttributeArray(i)
            self.program.setAttributeBuffer(i, acc["componentType"], acc.get("byteOffset",0), width, view.get("byteStride",0))
        indices, _ = upload(prim["indices"], QOpenGLBuffer.IndexBuffer)
        self.count = indices["count"]
        self.index_type = indices["componentType"]
        self.index_offset = indices.get("byteOffset",0)
        self.vao.release()

        material = doc["materials"][prim["material"]]
        pbr = material["pbrMetallicRoughness"]
        slots = ((pbr["baseColorTexture"],"pigment",2048),
                 (pbr["metallicRoughnessTexture"],"surfaceMap",1024),
                 (material["normalTexture"],"normalMap",1024))
        for unit, (slot, uniform, edge) in enumerate(slots):
            image = doc["images"][doc["textures"][slot["index"]]["source"]]
            buf = QBuffer()
            buf.setData(QByteArray(data(views[image["bufferView"]])))
            buf.open(QIODevice.ReadOnly)
            reader = QImageReader(buf)
            reader.setScaledSize(QSize(edge, edge))
            decoded = reader.read()
            if decoded.isNull():
                raise RuntimeError(reader.errorString())
            tex = QOpenGLTexture(decoded)
            if not tex.isCreated():
                raise RuntimeError("模型贴图载入失败")
            tex.setMinificationFilter(QOpenGLTexture.LinearMipMapLinear)
            tex.setMagnificationFilter(QOpenGLTexture.Linear)
            self.textures.append(tex)
            self.program.setUniformValue(self.program.uniformLocation(uniform), unit)
        self.fbo = QOpenGLFramebufferObject(FRAME_SIZE, FRAME_SIZE, QOpenGLFramebufferObject.CombinedDepthStencil)
        if not self.fbo.isValid():
            raise RuntimeError("模型帧缓冲不可用")
        self.context.doneCurrent()

    def _render(self, degrees):
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError("三维绘图上下文已断开")
        try:
            if not self.fbo.bind() or not self.program.bind():
                raise RuntimeError("无法绘制模型")
            gl = self.context.functions()
            gl.glViewport(0, 0, FRAME_SIZE, FRAME_SIZE)
            gl.glEnable(0x0B71)  # GL_DEPTH_TEST
            gl.glClearColor(0., 0., 0., 0.)
            gl.glClear(0x4000 | 0x0100)
            angle = math.radians(degrees)
            view = QMatrix4x4()
            focus = QVector3D(0, 0.491, 0)
            view.lookAt(focus+QVector3D(2*math.sin(angle), 0.035, 2*math.cos(angle)), focus, QVector3D(0,1,0))
            projection = QMatrix4x4()
            projection.ortho(-0.516,0.516,-0.516,0.516,0.1,5.0)
            self.program.setUniformValue(self.program.uniformLocation("view"), view)
            self.program.setUniformValue(self.program.uniformLocation("projection"), projection)
            for i, tex in enumerate(self.textures):
                tex.bind(i)
            self.vao.bind()
            self.draw_elements(0x0004,self.count,self.index_type,self.index_offset)
            self.vao.release()
            image = self.fbo.toImage()
            if image.isNull():
                raise RuntimeError("无法读取三维画面")
            return QPixmap.fromImage(image)
        finally:
            self.context.doneCurrent()

    def frame(self, yaw_degrees):
        key = round(yaw_degrees) % 360
        if self.backend == "fallback":
            key = (round(key / 15) * 15) % 360
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        if self.backend == "opengl":
            try:
                pix = self._render(key)
            except RuntimeError as exc:
                self.reason = str(exc)
                self.close()
                return self.frame(key)
        else:
            pix = QPixmap(str(self.folder / "fallback" / f"{key:03}.png"))
        self.cache[key] = pix
        if len(self.cache) > 24:
            self.cache.popitem(last=False)
        return pix

    def close(self):
        self.backend = "fallback"
        self.cache.clear()
        if self.context and self.surface and self.context.makeCurrent(self.surface):
            for obj in self.buffers + self.textures:
                obj.destroy()
            self.buffers.clear()
            self.textures.clear()
            self.vao = self.program = self.fbo = None
            self.context.doneCurrent()
        if self.surface:
            self.surface.destroy()
        self.surface = self.context = None


_models = {}


def model_renderer(root):
    key = Path(root).resolve()
    if key not in _models:
        _models[key] = MeshRenderer(key)
    return _models[key]


def _shutdown():
    if QGuiApplication.instance():
        for renderer in _models.values():
            renderer.close()
    _models.clear()


atexit.register(_shutdown)

