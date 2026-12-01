"""A small-step gait fitted to the unrigged Tripo 002 mesh (+Y up, +Z forward)."""
import math


PHASES = 16
CONTACT = 0.60
HALF_STEP = 0.047
ANGLE_STEP = 15
STRENGTHS = (0.5, 1.0)
# Only this part of the GL viewport changes. Walking atlases store this rectangle.
PATCH = (68, 238, 376, 272)

HIP = (0.232, 0.061)
KNEE = (0.137, 0.077)
ANKLE = (0.046, 0.060)
SHOULDER = (0.493, 0.064)
ELBOW = (0.382, 0.067)


def foot_target(phase, stride):
    """Ankle depth, lift and shoe pitch. Stance has constant backward velocity."""
    t = phase % 1.0
    distance = HALF_STEP * stride
    if t <= CONTACT:
        return distance * (1 - 2 * t / CONTACT), 0.0, 0.0
    swing = (t - CONTACT) / (1 - CONTACT)
    ease = swing * swing * (3 - 2 * swing)
    depth = distance * (-1 + 2 * (ease - (1 - CONTACT) * swing) / CONTACT)
    arch = math.sin(math.pi * swing) ** 2
    return depth, 0.033 * stride * arch, 0.31 * stride * arch * (1 - 2 * swing)


def _angle(a, b):
    return math.atan2(b[1] - a[1], a[0] - b[0])


def _affine(pivot, dest, angle):
    """cos, sin, Y translation, Z translation about the leg's local X axis."""
    c, s = math.cos(angle), math.sin(angle)
    y, z = pivot
    return c, s, dest[0] - c * y + s * z, dest[1] - s * y - c * z


def _point(p, transform):
    c, s, dy, dz = transform
    y, z = p
    return c * y - s * z + dy, s * y + c * z + dz


def limb_pose(phase, stride):
    """Absolute model-space transforms for thigh, shin, shoe, sleeve and cuff."""
    depth, rise, pitch = foot_target(phase, stride)
    hip = (HIP[0] - 0.009 * stride, HIP[1])
    ankle = (ANKLE[0] + rise, ANKLE[1] + depth)
    upper_len, lower_len = math.dist(HIP, KNEE), math.dist(KNEE, ANKLE)
    reach = math.dist(hip, ankle)
    cosine = (upper_len**2 + reach**2 - lower_len**2) / (2 * upper_len * reach)
    upper_angle = _angle(hip, ankle) + math.acos(max(-1.0, min(1.0, cosine)))
    thigh = _affine(HIP, hip, _angle(HIP, KNEE) - upper_angle)
    knee = _point(KNEE, thigh)
    shin = _affine(KNEE, knee, _angle(KNEE, ANKLE) - _angle(knee, ankle))
    shoe = _affine(ANKLE, ankle, pitch)
    swing = 0.22 * depth / HALF_STEP
    sleeve = _affine(SHOULDER, SHOULDER, swing)
    cuff = _affine(ELBOW, _point(ELBOW, sleeve), swing * 1.18 - 0.025 * stride)
    return thigh, shin, shoe, sleeve, cuff


GLSL = """
layout(location=3) in vec2 limbMask;
uniform bool walking;
uniform vec4 bones[10];

vec2 posed(vec2 p, vec4 bone) {
    return vec2(bone.x*p.x - bone.y*p.y, bone.y*p.x + bone.x*p.y) + bone.zw;
}

void applyGait(inout vec3 p, inout vec3 n) {
    if (!walking || max(limbMask.x, limbMask.y) < 0.001) return;
    int side = position.x < 0.016 ? 0 : 5;
    vec4 transform;
    float weight;
    if (limbMask.x > limbMask.y) {
        // Smoothly skin across the knee and ankle, preserving the whole shoe.
        vec4 shank = mix(bones[side+2], bones[side+1], smoothstep(0.047, 0.069, p.y));
        transform = mix(shank, bones[side], smoothstep(0.112, 0.158, p.y));
        weight = limbMask.x;
    } else {
        transform = mix(bones[side+4], bones[side+3], smoothstep(0.359, 0.406, p.y));
        weight = limbMask.y;
    }
    p.yz = mix(p.yz, posed(p.yz, transform), weight);
    n.yz = mix(n.yz, posed(n.yz, vec4(transform.xy, 0, 0)), weight);
}
"""
