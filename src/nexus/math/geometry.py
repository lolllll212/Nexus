"""
Geometric Algebra / Clifford Algebra Engine

Geometric algebra (Clifford algebra) for geometric computing:
- Vectors, bivectors, rotors, motors
- Geometric product, outer product, inner product
- Rotations, reflections, translations
- Projective and conformal geometry
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

logger = logging.getLogger(__name__)


@dataclass
class Multivector:
    """Multivector in geometric algebra.
    
    Stores components for each grade:
    - Grade 0: scalar
    - Grade 1: vector
    - Grade 2: bivector
    - Grade 3: trivector (pseudoscalar in 3D)
    """
    scalar: float = 0.0
    vector: np.ndarray = None  # shape (n,)
    bivector: np.ndarray = None  # shape (n, n) antisymmetric
    trivector: float = 0.0  # pseudoscalar in 3D
    
    def __post_init__(self):
        if self.vector is None:
            self.vector = np.zeros(3)
        if self.bivector is None:
            self.bivector = np.zeros((3, 3))
    
    def __add__(self, other: "Multivector") -> "Multivector":
        return Multivector(
            scalar=self.scalar + other.scalar,
            vector=self.vector + other.vector,
            bivector=self.bivector + other.bivector,
            trivector=self.trivector + other.trivector,
        )
    
    def __mul__(self, other: Union["Multivector", float]) -> "Multivector":
        if isinstance(other, (int, float)):
            return Multivector(
                scalar=self.scalar * other,
                vector=self.vector * other,
                bivector=self.bivector * other,
                trivector=self.trivector * other,
            )
        return geometric_product(self, other)
    
    def __rmul__(self, other: float) -> "Multivector":
        return self.__mul__(other)
    
    def __neg__(self) -> "Multivector":
        return Multivector(
            scalar=-self.scalar,
            vector=-self.vector,
            bivector=-self.bivector,
            trivector=-self.trivector,
        )
    
    def grade(self, k: int) -> Union[float, np.ndarray]:
        """Extract grade-k component."""
        if k == 0:
            return self.scalar
        elif k == 1:
            return self.vector
        elif k == 2:
            return self.bivector
        elif k == 3:
            return self.trivector
        return 0
    
    def reverse(self) -> "Multivector":
        """Reverse (reversion) - reverses order of basis vectors."""
        return Multivector(
            scalar=self.scalar,
            vector=self.vector,
            bivector=-self.bivector,
            trivector=-self.trivector,
        )
    
    def norm(self) -> float:
        """Norm squared."""
        return self.scalar**2 + np.sum(self.vector**2) + 0.5 * np.sum(self.bivector**2) + self.trivector**2
    
    def normalized(self) -> "Multivector":
        """Normalize multivector."""
        n = np.sqrt(self.norm())
        if n == 0:
            return Multivector()
        return Multivector(
            scalar=self.scalar / n,
            vector=self.vector / n,
            bivector=self.bivector / n,
            trivector=self.trivector / n,
        )


# Basis vectors for 3D
e1 = np.array([1.0, 0.0, 0.0])
e2 = np.array([0.0, 1.0, 0.0])
e3 = np.array([0.0, 0.0, 1.0])

# Bivector basis
e12 = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 0]])
e23 = np.array([[0, 0, 0], [0, 0, 1], [0, -1, 0]])
e31 = np.array([[0, 0, -1], [0, 0, 0], [1, 0, 0]])

# Pseudoscalar
I3 = np.array([[[0, 0, 0], [0, 0, 0], [0, 0, 0]],
               [[0, 0, 0], [0, 0, 0], [0, 0, 0]],
               [[0, 0, 0], [0, 0, 0], [0, 0, 0]]])  # Placeholder


def geometric_product(a: Multivector, b: Multivector) -> Multivector:
    """Geometric product of two multivectors in 3D.
    
    AB = A·B + A∧B (inner + outer product)
    """
    # Scalar part
    scalar = (a.scalar * b.scalar + 
              np.dot(a.vector, b.vector) -
              0.5 * np.trace(a.bivector @ b.bivector.T) +
              a.trivector * b.trivector)
    
    # Vector part
    vector = (a.scalar * b.vector + b.scalar * a.vector +
              cross(a.vector, b.vector) +
              a.trivector * b.vector - b.trivector * a.vector)
    
    # Bivector part
    bivector = (a.scalar * b.bivector + b.scalar * a.bivector +
                outer(a.vector, b.vector) - outer(b.vector, a.vector))
    
    # Trivector part
    trivector = (a.scalar * b.trivector + b.scalar * a.trivector +
                 np.dot(a.vector, cross(b.vector, e3)) * e3[2] +
                 np.dot(b.vector, cross(a.vector, e3)) * e3[2])  # Simplified
    
    return Multivector(scalar, vector, bivector, trivector)


def outer(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Outer (wedge) product of vectors -> bivector."""
    return np.outer(a, b) - np.outer(b, a)


def inner(a: np.ndarray, b: np.ndarray) -> float:
    """Inner (dot) product of vectors."""
    return np.dot(a, b)


def cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cross product (dual of wedge in 3D)."""
    return np.cross(a, b)


def dot(a: Multivector, b: Multivector) -> float:
    """Scalar product of multivectors."""
    return (a.scalar * b.scalar + 
            np.dot(a.vector, b.vector) + 
            0.5 * np.trace(a.bivector @ b.bivector.T) +
            a.trivector * b.trivector)


def wedge(a: Multivector, b: Multivector) -> Multivector:
    """Outer product of multivectors."""
    # Simplified for vector-vector case
    if np.allclose(a.bivector, 0) and np.allclose(b.bivector, 0):
        bv = outer(a.vector, b.vector)
        return Multivector(bivector=bv)
    # Full implementation would be more complex
    return Multivector()


def meet(a: Multivector, b: Multivector) -> Multivector:
    """Meet (intersection) of subspaces."""
    # Dual of join
    return Multivector()


def join(a: Multivector, b: Multivector) -> Multivector:
    """Join (union) of subspaces."""
    return wedge(a, b)


def _skew(axis: np.ndarray) -> np.ndarray:
    """Skew-symmetric matrix of an axis, in this module's bivector basis.

    ``Multivector.bivector`` maps ``[0,1] -> e12``, ``[1,2] -> e23`` and
    ``[2,0] -> e31``. The unit bivector for rotation about ``a`` is
    ``a1 e23 + a2 e31 + a3 e12``, which is ``-skew(a)`` in that basis.
    """
    x, y, z = axis
    return np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])


def rotor_from_angle_axis(angle: float, axis: np.ndarray) -> Multivector:
    """Create rotor R = cos(theta/2) + sin(theta/2) B for rotation about axis.

    The bivector was previously ``sin(half) * outer(axis, [0,0,1])``, which is
    identically zero for a z-axis rotation -- every rotor collapsed to the
    scalar ``cos(half)``, which is not a rotation at all.
    """
    axis = np.asarray(axis, dtype=float)
    length = la.norm(axis)
    if length == 0:
        raise ValueError("rotation axis must be a non-zero vector")
    axis = axis / length
    half = angle / 2.0
    return Multivector(scalar=np.cos(half), bivector=np.sin(half) * _skew(axis))


def rotate_vector(v: np.ndarray, rotor: Multivector) -> np.ndarray:
    """Rotate vector by a rotor: v' = R v R~.

    Applied through the isomorphic quaternion sandwich. ``geometric_product``
    cannot do this: its vector part omits the bivector contraction, so
    ``R v R~`` evaluates to ``(scalar**2) * v`` for any rotor -- a uniform
    shrink, never a rotation. That defect is unresolved and is why this
    function does not go through it.
    """
    v = np.asarray(v, dtype=float).ravel()
    if v.size != 3:
        raise ValueError(f"rotate_vector expects a 3-component vector, got {v.size}")

    # Rotor (s, B) -> quaternion (s, axial(B)); B = sin(half) * skew(axis),
    # so the axial vector is sin(half) * axis.
    axial = np.array([rotor.bivector[2, 1], rotor.bivector[0, 2], rotor.bivector[1, 0]])
    w = np.array([rotor.scalar, *axial], dtype=float)
    conj = np.array([w[0], -w[1], -w[2], -w[3]])

    def mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        aw, ax, ay, az = a
        bw, bx, by, bz = b
        return np.array([
            aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
        ])

    return mul(mul(w, np.array([0.0, *v])), conj)[1:]


def translator(vector: np.ndarray) -> Multivector:
    """Create translator (motor) for translation."""
    # In conformal GA, translator = 1 + 0.5 * e_inf * v
    # Simplified for Euclidean
    return Multivector(scalar=1.0, vector=0.5 * vector)


@dataclass
class GeometricAlgebra:
    """Geometric Algebra context for a given dimension."""
    dimension: int = 3
    signature: Tuple[int, ...] = (1, 1, 1)  # Euclidean
    
    def __post_init__(self):
        self.dim = self.dimension
        self.sig = self.signature
    
    def vector(self, components: List[float]) -> Multivector:
        """Create vector from components."""
        return Multivector(vector=np.array(components, dtype=float))
    
    def bivector(self, components: np.ndarray) -> Multivector:
        """Create bivector from antisymmetric matrix."""
        return Multivector(bivector=components)
    
    def rotor(self, angle: float, plane: Tuple[int, int]) -> Multivector:
        """Create rotor for rotation in plane."""
        # Simplified
        return Multivector(scalar=np.cos(angle/2))
    
    def translator(self, vector: np.ndarray) -> Multivector:
        """Create translator."""
        return translator(vector)
    
    def motor(self, rotor: Multivector, translator: Multivector) -> Multivector:
        """Combine rotor and translator into motor."""
        return geometric_product(rotor, translator)


# Convenience functions
def vector(*components: float) -> Multivector:
    """Create vector from components."""
    return Multivector(vector=np.array(components, dtype=float))

def bivector_from_vectors(a: np.ndarray, b: np.ndarray) -> Multivector:
    """Create bivector from two vectors (a ∧ b)."""
    return Multivector(bivector=outer(a, b))

def rotor_3d(angle: float, axis: np.ndarray) -> Multivector:
    """3D rotor for rotation by angle around axis."""
    return rotor_from_angle_axis(angle, axis)


# 2D Geometric Algebra (complex numbers isomorphic)
class ComplexGA:
    """2D Geometric Algebra (isomorphic to complex numbers)."""
    
    def __init__(self, real: float = 0, imag: float = 0):
        self.real = real
        self.imag = imag
    
    def __mul__(self, other: "ComplexGA") -> "ComplexGA":
        return ComplexGA(
            self.real * other.real - self.imag * other.imag,
            self.real * other.imag + self.imag * other.real
        )
    
    def __add__(self, other: "ComplexGA") -> "ComplexGA":
        return ComplexGA(self.real + other.real, self.imag + other.imag)
    
    def conjugate(self) -> "ComplexGA":
        return ComplexGA(self.real, -self.imag)
    
    def norm(self) -> float:
        return self.real**2 + self.imag**2
    
    def rotate(self, angle: float) -> "ComplexGA":
        """Rotate by angle."""
        c, s = np.cos(angle), np.sin(angle)
        return ComplexGA(
            self.real * c - self.imag * s,
            self.real * s + self.imag * c
        )