"""Ground navigation in the coordinate system of the 1400 × 1000 room photograph."""
import heapq
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF
from gait import CONTACT, HALF_STEP


# Orthographic height in model_renderer. One stance sweep displaces two half steps.
TRAVEL_PER_CYCLE = (2 * HALF_STEP / CONTACT) / 1.032
CYCLES_PER_SECOND = 1.65


def polygon(coords):
    return QPolygonF([QPointF(x, y) for x, y in coords])


# The cabinet toe kicks, the table's rear edge and the sofa bound this aisle.
FLOOR = polygon([(77,644),(244,598),(494,617),(535,611),(554,636),
                 (648,643),(678,637),(803,643),(824,657),(814,682),
                 (745,677),(713,671),(706,652),(681,650),(669,667),
                 (491,656),(405,688),(381,732),(282,752),(153,728),
                 (140,697),(126,678),(77,660)])
PORTALS = tuple(QPointF(x, y) for x,y in
                [(150,653),(260,639),(440,637),(520,635),(555,646),
                 (643,651),(670,646),(697,644),(723,648),(767,654),
                 (340,691),(282,727)])
HOME = QPointF(395,657)
NOTES = ((QPointF(247,635),"厨房窗边"), (QPointF(777,659),"电视柜前"), (QPointF(284,730),"沙发旁"))
FREE = "移动鼠标找落脚点，点击地板让她走过去。"
FINISH = "3/3 · 找齐了！点「听小曲」，听听刚才的三个音。"


def distance(a, b):
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def walkable(point):
    return FLOOR.containsPoint(point, Qt.FillRule.OddEvenFill)


def clear_segment(a, b):
    count = max(1, math.ceil(distance(a,b) / 4))
    return all(walkable(a + (b-a)*(i/count)) for i in range(count+1))


def route(start, goal):
    if not walkable(goal):
        return []
    if clear_segment(start, goal):
        return [QPointF(goal)]
    points = [start, goal, *PORTALS]
    pending = [(0., 0)]
    costs, parent = {0: 0.}, {}
    while pending:
        cost, i = heapq.heappop(pending)
        if i == 1:
            path = []
            while i:
                path.append(QPointF(points[i]))
                i = parent[i]
            return path[::-1]
        if cost > costs[i]:
            continue
        for j, point in enumerate(points):
            length = cost + distance(points[i], point)
            if length < costs.get(j, math.inf) and clear_segment(points[i], point):
                costs[j], parent[j] = length, i
                heapq.heappush(pending, (length, j))
    return []


def view_rect(w, h):
    # Both the furniture masks and the click map use this exact source-to-widget transform.
    # Keep the entire interactive strip reachable even in portrait / ultrawide windows.
    # Where cover would remove a destination, centre the image on a solid matte.
    scale = min(w / 860, h / 365, max(w / 1400, h / 1000, min(w / 1120, h / 520)))
    left = min(0., max(w - 1400*scale, w/2 - 545*scale))
    top = min(0., max(h - 1000*scale, h/2 - 619*scale))
    if scale * 1400 < w:
        left = (w - 1400*scale)/2
    else:
        left = max(left, -45*scale)  # 32 photo pixels before the leftmost floor vertex
    if scale * 1000 < h:
        top = (h - 1000*scale)/2
    else:
        top = max(top, -415*scale)
    return QRectF(left, top, 1400*scale, 1000*scale)


def project(point, view):
    return view.topLeft() + point * (view.width()/1400)


def unproject(point, view):
    return (point - view.topLeft()) / (view.width()/1400)


def body_height(point):
    # Perspective along the floor: standing further into the image reduces apparent height.
    return 156 + (point.y() - 595)*.47


class RoomWalk:
    def __init__(self, yaw=0):
        self.position = QPointF(HOME)
        self.destination = None
        self.path = []
        self.speed = 0.
        self.phase = 0.
        self.stride = 0.
        self.yaw = yaw
        self.game = False
        self.collected = 0
        self.status = FREE

    @property
    def note(self):
        return NOTES[self.collected][0] if self.game else None

    def guidance(self):
        if self.game:
            return self.hint()
        return FINISH if self.collected == len(NOTES) else FREE

    def cancel_walk(self):
        self.path = []
        self.destination = None
        self.speed = self.phase = self.stride = 0.

    def start_game(self):
        self.cancel_walk()
        self.game, self.collected = True, 0
        self.status = self.hint()

    def stop_game(self):
        self.cancel_walk()
        self.game = False
        self.collected = 0
        self.status = FREE

    def hint(self):
        return f"已找到 {self.collected}/3 · 下一枚音符在{NOTES[self.collected][1]}。"

    def go(self, point):
        steps = route(self.position, point)
        if not steps:
            return False
        # Redirecting to the opposite side should turn the body first. Carrying
        # its old speed along the new path makes it slide backwards.
        previous = self.path[0] - self.position if self.path else None
        if previous is not None and QPointF.dotProduct(previous, steps[0] - self.position) < 0:
            self.speed = self.stride = 0.
        self.path = steps
        self.destination = QPointF(point)
        return True

    def step(self, seconds):
        if not self.path:
            return
        dt = min(.1, max(0., seconds))
        delta = self.path[0] - self.position
        # Foreshortening makes a projected vertical step shorter than a lateral one.
        d = math.hypot(delta.x(), delta.y()*2.2)
        heading = math.degrees(math.atan2(-delta.x(), delta.y()*2.2)) % 360
        twist = (heading - self.yaw + 180) % 360 - 180
        if d > .2:
            self.yaw = (self.yaw + max(-dt*300, min(dt*300, twist))) % 360
        cycle_distance = body_height(self.position) * TRAVEL_PER_CYCLE
        vmax = cycle_distance * CYCLES_PER_SECOND
        acceleration = vmax * 2.8
        braking = math.sqrt(2 * acceleration * d) if len(self.path) == 1 else vmax
        alignment = max(0., min(1., (40 - abs(twist)) / 28))
        target = min(vmax, braking) * alignment
        self.speed += max(-dt*acceleration, min(dt*acceleration, target-self.speed))
        self.stride = min(1., self.speed/vmax)
        advance = min(d, self.speed * dt)
        if advance > 0:
            self.position += delta * (advance/d)
            self.phase = (self.phase + advance / (cycle_distance*self.stride)) % 1
        if d <= advance + .4:
            self.position = self.path.pop(0)
            if not self.path:
                self.cancel_walk()
                if self.game and distance(self.position, self.note) < 15:
                    self.collected += 1
                    if self.collected == len(NOTES):
                        self.game = False
                        self.status = FINISH
                    else:
                        self.status = self.hint()


def marker_center(point, view):
    return project(point, view) - QPointF(0, max(12., min(21., view.width()*.02)))


def note_hit(note, point, view):
    return note is not None and (distance(marker_center(note, view), point) < 20 or
                                 distance(project(note, view), point) < 11)


def paint_markers(p, walk, view, hover=None):
    p.save()
    if walk.destination is not None:
        # Anchor the dotted line to the goal so the dots stay fixed as she approaches.
        path = QPainterPath(project(walk.destination, view))
        for point in reversed(walk.path[:-1]):
            path.lineTo(project(point, view))
        path.lineTo(project(walk.position, view))
        pen = QPen(QColor(38, 85, 69, 165), 2.6, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap)
        pen.setDashPattern([.25, 3.6])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        foot = project(walk.destination, view)
        p.setBrush(QColor(252,244,199,105))
        p.setPen(QPen(QColor("#427768"),1.5))
        p.drawEllipse(foot, 9, 3.4)
    if hover is not None and walkable(hover):
        foot = project(hover, view)
        p.setBrush(QColor(255, 254, 235, 145))
        p.setPen(QPen(QColor("#226451"), 1.5))
        p.drawEllipse(foot, 10., 4.)
    if walk.note is not None:
        base = project(walk.note, view)
        center = marker_center(walk.note, view)
        size = max(9., min(14., view.width()*.014))
        p.setBrush(QColor(94,70,42,46))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(base, size*.8, size*.20)
        p.setPen(QPen(QColor("#805a32"), 1.4))
        p.drawLine(center,base)
        p.setBrush(QColor("#ffe2a5"))
        p.drawEllipse(center,size,size)
        p.translate(center)
        p.scale(size/13,size/13)
        p.setBrush(QColor("#654929"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(-2.3,4),3.7,2.7)
        p.setPen(QPen(QColor("#654929"),2.1,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawPolyline(QPolygonF([QPointF(.7,3.7),QPointF(.7,-6),QPointF(5.4,-4.2)]))
    p.restore()


# Foreground contour of the coffee table, couch and armchair, traced from room.jpg.
FRONT_MASK = QPainterPath()
for points in (
    [(395,738),(399,732),(486,688),(501,677),(509,675),(670,698),(701,704),
     (803,721),(808,728),(760,809),(752,827),(730,825),(720,855),(471,833),
     (446,818),(438,809),(440,758),(397,748)],
    [(0,676),(72,659),(104,659),(121,671),(130,694),(130,743),(207,758),
     (270,777),(295,800),(320,801),(433,805),(493,823),(637,853),(753,892),
     (781,912),(807,860),(838,813),(871,804),(910,804),(940,822),
     (959,848),(966,923),(966,1000),(0,1000)],
    [(846,692),(844,639),(848,616),(861,606),(916,601),(919,583),(945,579),
     (999,580),(1008,552),(1037,535),(1071,527),(1090,527),(1105,540),
     (1111,559),(1103,690),(1095,720),(1077,739),(1062,775),(1050,777),
     (1047,749),(1023,753),(1017,818),(1008,824),(997,822),(996,765),
     (906,741),(899,788),(888,788),(883,783),(884,732),(861,724)],
    [(670,676),(679,670),(686,666),(674,665),(688,660),(688,653),(682,648),
     (695,649),(696,640),(704,641),(711,654),(700,656),(699,667),(712,667),
     (720,675),(721,683),(710,694),(706,708),(700,726),(687,728),(680,718),
     (678,701),(684,696),(683,683),(674,680)]
):
    FRONT_MASK.addPolygon(polygon(points))
    FRONT_MASK.closeSubpath()
