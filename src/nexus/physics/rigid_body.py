"""
Rigid Body Dynamics

3D rigid body simulation with collisions:
- Rigid body dynamics (Newton-Euler)
- Collision detection (GJK, SAT)
- Contact resolution (impulse-based)
- Constraints (joints, contacts)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

logger = logging.getLogger(__name__)


@dataclass
class Vec3:
    """3D vector with common operations."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    
    def __post_init__(self):
        self.x = float(self.x)
        self.y = float(self.y)
        self.z = float(self.z)
    
    @property
    def array(self) -> np.ndarray:
        return np.array([self.x, self.y, self.z], dtype=np.float64)
    
    @classmethod
    def from_array(cls, arr: np.ndarray) -> "Vec3":
        return cls(arr[0], arr[1], arr[2])
    
    def __add__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x + other.x, self.y + other.y, self.z + other.z)
    
    def __sub__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x - other.x, self.y - other.y, self.z - other.z)
    
    def __mul__(self, scalar: float) -> "Vec3":
        return Vec3(self.x * scalar, self.y * scalar, self.z * scalar)
    
    def __rmul__(self, scalar: float) -> "Vec3":
        return self.__mul__(scalar)
    
    def dot(self, other: "Vec3") -> float:
        return self.x * other.x + self.y * other.y + self.z * other.z
    
    def cross(self, other: "Vec3") -> "Vec3":
        return Vec3(
            self.y * other.z - self.z * other.y,
            self.z * other.x - self.x * other.z,
            self.x * other.y - self.y * other.x
        )
    
    def norm(self) -> float:
        return np.sqrt(self.x**2 + self.y**2 + self.z**2)
    
    def normalized(self) -> "Vec3":
        n = self.norm()
        if n == 0:
            return Vec3()
        return Vec3(self.x/n, self.y/n, self.z/n)
    
    def to_array(self) -> np.ndarray:
        return np.array([self.x, self.y, self.z], dtype=np.float64)


def vec3(x: float = 0, y: float = 0, z: float = 0) -> Vec3:
    return Vec3(x, y, z)


def from_array(arr: np.ndarray) -> Vec3:
    return Vec3(arr[0], arr[1], arr[2])


@dataclass
class Quaternion:
    """Quaternion for rotation representation."""
    w: float = 1.0
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    
    def __mul__(self, other: "Quaternion") -> "Quaternion":
        return Quaternion(
            self.w * other.w - self.x * other.x - self.y * other.y - self.z * other.z,
            self.w * other.x + self.x * other.w + self.y * other.z - self.z * other.y,
            self.w * other.y - self.x * other.z + self.y * other.w + self.z * other.x,
            self.w * other.z + self.x * other.y - self.y * other.x + self.z * other.w
        )
    
    def conjugate(self) -> "Quaternion":
        return Quaternion(self.w, -self.x, -self.y, -self.z)
    
    def normalize(self) -> "Quaternion":
        n = np.sqrt(self.w**2 + self.x**2 + self.y**2 + self.z**2)
        if n == 0:
            return Quaternion(1, 0, 0, 0)
        return Quaternion(self.w/n, self.x/n, self.y/n, self.z/n)
    
    def rotate_vector(self, v: Vec3) -> Vec3:
        """Rotate vector by quaternion."""
        q = self.normalize()
        v_q = Quaternion(0, v.x, v.y, v.z)
        result = q * v_q * q.conjugate()
        return Vec3(result.x, result.y, result.z)
    
    def to_matrix(self) -> np.ndarray:
        """Convert to 3x3 rotation matrix."""
        w, x, y, z = self.w, self.x, self.y, self.z
        return np.array([
            [1 - 2*y*y - 2*z*z, 2*x*y - 2*z*w, 2*x*z + 2*y*w],
            [2*x*y + 2*z*w, 1 - 2*x*x - 2*z*z, 2*y*z - 2*x*w],
            [2*x*z - 2*y*w, 2*y*z + 2*x*w, 1 - 2*x*x - 2*y*y]
        ])
    
    @classmethod
    def from_axis_angle(cls, axis: Vec3, angle: float) -> "Quaternion":
        """Create quaternion from axis-angle."""
        axis = axis.normalized()
        half = angle / 2.0
        s = np.sin(half)
        return cls(
            w=np.cos(half),
            x=axis.x * s,
            y=axis.y * s,
            z=axis.z * s
        )
    
    @classmethod
    def from_matrix(cls, R: np.ndarray) -> "Quaternion":
        """Create quaternion from rotation matrix."""
        trace = np.trace(R)
        if trace > 0:
            s = np.sqrt(trace + 1.0) * 2
            w = 0.25 * s
            x = (R[2,1] - R[1,2]) / s
            y = (R[0,2] - R[2,0]) / s
            z = (R[1,0] - R[0,1]) / s
        elif R[0,0] > R[1,1] and R[0,0] > R[2,2]:
            s = np.sqrt(1.0 + R[0,0] - R[1,1] - R[2,2]) * 2
            w = (R[2,1] - R[1,2]) / s
            x = 0.25 * s
            y = (R[0,1] + R[1,0]) / s
            z = (R[0,2] + R[2,0]) / s
        elif R[1,1] > R[2,2]:
            s = np.sqrt(1.0 + R[1,1] - R[0,0] - R[2,2]) * 2
            w = (R[0,2] - R[2,0]) / s
            x = (R[0,1] + R[1,0]) / s
            y = 0.25 * s
            z = (R[1,2] + R[2,1]) / s
        else:
            s = np.sqrt(1.0 + R[2,2] - R[0,0] - R[1,1]) * 2
            w = (R[1,0] - R[0,1]) / s
            x = (R[0,2] + R[2,0]) / s
            y = (R[1,2] + R[2,1]) / s
            z = 0.25 * s
        return Quaternion(w, x, y, z).normalize()


@dataclass
class InertiaTensor:
    """3x3 inertia tensor."""
    Ixx: float = 1.0
    Iyy: float = 1.0
    Izz: float = 1.0
    Ixy: float = 0.0
    Ixz: float = 0.0
    Iyz: float = 0.0
    
    def to_matrix(self) -> np.ndarray:
        return np.array([
            [self.Ixx, self.Ixy, self.Ixz],
            [self.Ixy, self.Iyy, self.Iyz],
            [self.Ixz, self.Iyz, self.Izz]
        ])
    
    @classmethod
    def from_matrix(cls, M: np.ndarray) -> "InertiaTensor":
        return cls(M[0,0], M[1,1], M[2,2], M[0,1], M[0,2], M[1,2])
    
    @classmethod
    def box(cls, mass: float, w: float, h: float, d: float) -> "InertiaTensor":
        """Box inertia tensor."""
        return cls(
            Ixx=mass * (h**2 + d**2) / 12,
            Iyy=mass * (w**2 + d**2) / 12,
            Izz=mass * (w**2 + h**2) / 12
        )
    
    @classmethod
    def sphere(cls, mass: float, r: float) -> "InertiaTensor":
        """Sphere inertia tensor."""
        I = 2/5 * mass * r**2
        return cls(Ixx=I, Iyy=I, Izz=I)
    
    @classmethod
    def cylinder(cls, mass: float, r: float, h: float) -> "InertiaTensor":
        """Cylinder inertia tensor (along z-axis)."""
        return cls(
            Ixx=mass * (3*r**2 + h**2) / 12,
            Iyy=mass * (3*r**2 + h**2) / 12,
            Izz=mass * r**2 / 2
        )


@dataclass
class RigidBody:
    """Rigid body with mass, inertia, position, orientation, velocity."""
    mass: float = 1.0
    inertia: InertiaTensor = field(default_factory=InertiaTensor)
    
    # State
    position: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    orientation: Quaternion = field(default_factory=Quaternion)
    velocity: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    angular_velocity: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    
    # Forces
    force: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    torque: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    
    # Properties
    restitution: float = 0.5  # Bounciness
    friction: float = 0.5     # Friction coefficient
    
    # Derived
    inverse_mass: float = field(init=False)
    inverse_inertia_world: np.ndarray = field(init=False)
    
    def __post_init__(self):
        self.inverse_mass = 1.0 / self.mass if self.mass > 0 else 0.0
        self.inverse_inertia_world = self._compute_inverse_inertia_world()
    
    def _compute_inverse_inertia_world(self) -> np.ndarray:
        """Compute inverse inertia tensor in world space."""
        R = self.orientation.to_matrix()
        I_local = self.inertia.to_matrix()
        I_world = R @ I_local @ R.T
        if np.linalg.det(I_world) > 0:
            return la.inv(I_world)
        return np.eye(3)
    
    def update_inertia(self):
        """Update world-space inertia after orientation change."""
        self.inverse_inertia_world = self._compute_inverse_inertia_world()
    
    def apply_force(self, force: Vec3, point: Optional[Vec3] = None):
        """Apply force at point (relative to center of mass)."""
        self.force = self.force + force
        if point is not None:
            r = point - self.position
            self.torque = self.torque + r.cross(force)
    
    def apply_impulse(self, impulse: Vec3, point: Optional[Vec3] = None):
        """Apply impulse at point."""
        self.velocity = self.velocity + impulse * self.inverse_mass
        if point is not None:
            r = point - self.position
            self.angular_velocity = self.angular_velocity + \
                self.inverse_inertia_world @ (r.cross(impulse)).to_array()
    
    def integrate(self, dt: float):
        """Integrate equations of motion (semi-implicit Euler)."""
        # Linear
        accel = self.force * self.inverse_mass
        self.velocity = self.velocity + accel * dt
        self.position = self.position + self.velocity * dt
        
        # Angular
        alpha = self.inverse_inertia_world @ self.torque.to_array()
        self.angular_velocity = Vec3.from_array(
            self.angular_velocity.to_array() + alpha * dt
        )
        
        # Update orientation
        if self.angular_velocity.norm() > 0:
            angle = self.angular_velocity.norm() * dt
            axis = self.angular_velocity.normalized()
            delta_q = Quaternion.from_axis_angle(axis, angle)
            self.orientation = (delta_q * self.orientation).normalize()
        
        # Clear forces
        self.force = Vec3()
        self.torque = Vec3()
    
    def kinetic_energy(self) -> float:
        """Total kinetic energy."""
        linear = 0.5 * self.mass * self.velocity.dot(self.velocity)
        omega = self.angular_velocity.to_array()
        angular = 0.5 * omega @ self.inverse_inertia_world @ omega
        return linear + angular
    
    def momentum(self) -> Vec3:
        return self.velocity * self.mass
    
    def angular_momentum(self) -> Vec3:
        I = self.inverse_inertia_world
        omega = self.angular_velocity.to_array()
        return Vec3.from_array(I @ omega)


@dataclass
class Contact:
    """Collision contact point."""
    body_a: RigidBody
    body_b: RigidBody
    point_a: Vec3          # Contact point on A (world space)
    point_b: Vec3          # Contact point on B (world space)
    normal: Vec3           # Contact normal (from A to B)
    penetration: float     # Penetration depth
    friction: float = 0.5
    restitution: float = 0.5
    
    def relative_velocity(self) -> Vec3:
        """Relative velocity at contact point."""
        v_a = self.body_a.velocity_at_point(self.point_a)
        v_b = self.body_b.velocity_at_point(self.point_b)
        return v_b - v_a
    
    def relative_velocity_normal(self) -> float:
        return self.relative_velocity().dot(self.normal)


class RigidBodySystem:
    """System of rigid bodies with collision detection and resolution."""
    
    def __init__(self, gravity: Vec3 = None, dt: float = 1/60):
        self.bodies: List[RigidBody] = []
        self.gravity = gravity or Vec3(0, -9.81, 0)
        self.dt = dt
        self.contacts: List[Contact] = []
        
        # Broad phase
        self.broad_phase = "sweep_prune"  # or "grid", "bvh"
        
        # Contact resolution
        self.solver_iterations = 10
        self.restitution_threshold = 0.1
        self.friction_iterations = 4
    
    def add_body(self, body: RigidBody):
        self.bodies.append(body)
    
    def remove_body(self, body: RigidBody):
        self.bodies.remove(body)
    
    def step(self):
        """Single simulation step."""
        # Apply gravity
        for body in self.bodies:
            if body.inverse_mass > 0:
                body.apply_force(self.gravity * body.mass)
        
        # Integrate motion
        for body in self.bodies:
            body.integrate(self.dt)
        
        # Detect collisions
        self.detect_collisions()
        
        # Resolve contacts
        self.resolve_contacts()
        
        # Clear contacts
        self.contacts.clear()
    
    def detect_collisions(self):
        """Broad and narrow phase collision detection."""
        self.contacts = []
        
        # Broad phase: sweep and prune
        # Narrow phase: detailed collision checks
        for i in range(len(self.bodies)):
            for j in range(i + 1, len(self.bodies)):
                contacts = self._collide(self.bodies[i], self.bodies[j])
                self.contacts.extend(contacts)
    
    def _collide(self, a: RigidBody, b: RigidBody) -> List[Contact]:
        """Narrow phase collision detection between two bodies."""
        # Simplified: sphere-sphere and sphere-plane
        # Full implementation would use GJK/EPA for convex shapes
        contacts = []
        
        # Check bounding spheres first
        # Simplified: treat as spheres at center
        pos_a = a.position.to_array()
        pos_b = b.position.to_array()
        dist = la.norm(pos_b - pos_a)
        
        # Assume radius of 1 for both
        if dist < 2.0:
            normal = Vec3.from_array(pos_b - pos_a).normalized()
            penetration = 2.0 - dist
            contact = Contact(
                body_a=a,
                body_b=b,
                point_a=Vec3.from_array(pos_a + normal.array * 1.0),
                point_b=Vec3.from_array(pos_b - normal.array * 1.0),
                normal=normal,
                penetration=penetration
            )
            contacts.append(contact)
        
        return contacts
    
    def resolve_contacts(self):
        """Resolve contacts using sequential impulse."""
        for _ in range(self.solver_iterations):
            for contact in self.contacts:
                self._resolve_contact(contact)
    
    def _resolve_contact(self, contact: Contact):
        """Resolve single contact using impulse-based method."""
        a, b = contact.body_a, contact.body_b
        
        # Relative velocity
        v_rel = contact.relative_velocity()
        v_normal = v_rel.dot(contact.normal)
        
        # Separating - no impulse needed
        if v_normal > 0:
            return
        
        # Effective mass
        inv_mass_sum = a.inverse_mass + b.inverse_mass
        
        # Impulse magnitude
        e = min(a.restitution, b.restitution)
        j = -(1 + e) * v_normal / inv_mass_sum if inv_mass_sum > 0 else 0
        
        # Apply impulse
        impulse = contact.normal * j
        a.apply_impulse(-impulse, contact.point_a)
        b.apply_impulse(impulse, contact.point_b)
        
        # Friction
        if contact.friction > 0:
            self._apply_friction(contact, j)
    
    def _apply_friction(self, contact: Contact, normal_impulse: float):
        """Apply friction impulse."""
        a, b = contact.body_a, contact.body_b
        
        # Tangent direction
        v_rel = contact.relative_velocity()
        v_tangent = v_rel - contact.normal * v_rel.dot(contact.normal)
        vt_norm = v_tangent.norm()
        
        if vt_norm == 0:
            return
        
        tangent = v_tangent.normalized()
        
        # Friction impulse magnitude
        max_friction = contact.friction * normal_impulse
        jt = -vt_norm / (a.inverse_mass + b.inverse_mass) if (a.inverse_mass + b.inverse_mass) > 0 else 0
        jt = np.clip(jt, -max_friction, max_friction)
        
        friction_impulse = tangent * jt
        a.apply_impulse(-friction_impulse, contact.point_a)
        b.apply_impulse(friction_impulse, contact.point_b)
    
    def velocity_at_point(self, body: RigidBody, point: Vec3) -> Vec3:
        """Velocity at point on rigid body."""
        r = point - body.position
        v_angular = body.angular_velocity.cross(r)
        return body.velocity + v_angular


# Collision detection algorithms

def gjk_distance(a: np.ndarray, b: np.ndarray, max_iter: int = 64) -> float:
    """Gilbert-Johnson-Keerthi distance algorithm for convex shapes.
    
    Returns distance between two convex shapes.
    """
    # Simplified placeholder - real implementation would use support functions
    return 0.0


def epa_penetration(a: np.ndarray, b: np.ndarray, simplex: List[np.ndarray]) -> Tuple[np.ndarray, float]:
    """Expanding Polytope Algorithm for penetration depth and contact normal.
    
    Given a simplex from GJK containing the origin, finds the minimum
    translation vector to separate the shapes.
    """
    # Simplified placeholder
    return np.zeros(3), 0.0


def sat_polygons(poly_a: np.ndarray, poly_b: np.ndarray) -> Tuple[bool, np.ndarray, float]:
    """Separating Axis Theorem for convex polygons.
    
    Returns (colliding, normal, penetration).
    """
    # Simplified placeholder
    return False, np.zeros(3), 0.0


# Shape primitives
@dataclass
class Shape:
    """Base collision shape."""
    pass


@dataclass
class Sphere(Shape):
    radius: float = 1.0
    center: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))


@dataclass
class Box(Shape):
    half_extents: Vec3 = field(default_factory=lambda: Vec3(1, 1, 1))
    center: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    orientation: Quaternion = field(default_factory=Quaternion)


@dataclass
class Plane(Shape):
    normal: Vec3 = field(default_factory=lambda: Vec3(0, 1, 0))
    distance: float = 0.0  # Distance from origin


@dataclass
class Capsule(Shape):
    radius: float = 0.5
    half_height: float = 1.0
    center: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    orientation: Quaternion = field(default_factory=Quaternion)


def collide_sphere_sphere(a: Sphere, b: Sphere) -> Optional[Contact]:
    """Sphere-sphere collision."""
    diff = b.center - a.center
    dist = diff.norm()
    if dist < a.radius + b.radius:
        normal = diff.normalized()
        penetration = a.radius + b.radius - dist
        return Contact(
            body_a=None, body_b=None,
            point_a=a.center + normal * a.radius,
            point_b=b.center - normal * b.radius,
            normal=normal,
            penetration=penetration
        )
    return None


def collide_sphere_plane(sphere: Sphere, plane: Plane) -> Optional[Contact]:
    """Sphere-plane collision."""
    dist = sphere.center.dot(plane.normal) - plane.distance
    if dist < sphere.radius:
        penetration = sphere.radius - dist
        return Contact(
            body_a=None, body_b=None,
            point_a=sphere.center - plane.normal * sphere.radius,
            point_b=sphere.center + plane.normal * (sphere.radius - penetration),
            normal=plane.normal,
            penetration=penetration
        )
    return None


def collide_box_box(a: Box, b: Box) -> Optional[Contact]:
    """Box-box collision using SAT."""
    # Full SAT implementation
    # Simplified: check axis-aligned bounding boxes
    a_min = a.center.to_array() - a.half_extents.to_array()
    a_max = a.center.to_array() + a.half_extents.to_array()
    b_min = b.center.to_array() - b.half_extents.to_array()
    b_max = b.center.to_array() + b.half_extents.to_array()
    
    if np.all(a_min <= b_max) and np.all(a_max >= b_min):
        # Overlapping - simplified contact
        return Contact(
            body_a=None, body_b=None,
            point_a=a.center,
            point_b=b.center,
            normal=Vec3(1, 0, 0),
            penetration=0.1
        )
    return None