"""Tests for the Calculator class."""

import pytest

from calculator import Calculator


class TestCalculator:
    """Test cases for the Calculator class."""

    def setup_method(self):
        """Create a fresh Calculator instance for each test."""
        self.calc = Calculator()

    def test_add_positive_integers(self):
        """Test adding two positive integers."""
        assert self.calc.add(2, 3) == 5

    def test_add_negative_integers(self):
        """Test adding two negative integers."""
        assert self.calc.add(-1, -1) == -2

    def test_add_mixed_sign(self):
        """Test adding a positive and a negative integer."""
        assert self.calc.add(-1, 1) == 0

    def test_add_zero(self):
        """Test adding zero."""
        assert self.calc.add(0, 5) == 5
        assert self.calc.add(0, 0) == 0

    def test_add_floats(self):
        """Test adding floats."""
        assert self.calc.add(0.1, 0.2) == pytest.approx(0.3)

    def test_subtract_positive_integers(self):
        """Test subtracting two positive integers."""
        assert self.calc.subtract(5, 3) == 2

    def test_subtract_negative_integers(self):
        """Test subtracting negative integers."""
        assert self.calc.subtract(-1, -1) == 0

    def test_subtract_mixed_sign(self):
        """Test subtracting with mixed signs."""
        assert self.calc.subtract(-1, 1) == -2

    def test_subtract_zero(self):
        """Test subtracting zero."""
        assert self.calc.subtract(5, 0) == 5
        assert self.calc.subtract(0, 0) == 0

    def test_subtract_floats(self):
        """Test subtracting floats."""
        assert self.calc.subtract(0.3, 0.1) == pytest.approx(0.2)

    def test_multiply_positive_integers(self):
        """Test multiplying two positive integers."""
        assert self.calc.multiply(3, 4) == 12

    def test_multiply_negative_integers(self):
        """Test multiplying two negative integers."""
        assert self.calc.multiply(-2, -3) == 6

    def test_multiply_mixed_sign(self):
        """Test multiplying with mixed signs."""
        assert self.calc.multiply(-2, 3) == -6

    def test_multiply_by_zero(self):
        """Test multiplying by zero."""
        assert self.calc.multiply(5, 0) == 0
        assert self.calc.multiply(0, 0) == 0

    def test_multiply_floats(self):
        """Test multiplying floats."""
        assert self.calc.multiply(0.5, 2.0) == pytest.approx(1.0)

    def test_divide_positive_integers(self):
        """Test dividing two positive integers."""
        assert self.calc.divide(10, 2) == 5

    def test_divide_negative_integers(self):
        """Test dividing negative integers."""
        assert self.calc.divide(-6, -2) == 3

    def test_divide_mixed_sign(self):
        """Test dividing with mixed signs."""
        assert self.calc.divide(-6, 2) == -3

    def test_divide_floats(self):
        """Test dividing floats."""
        assert self.calc.divide(1.0, 2.0) == pytest.approx(0.5)

    def test_divide_by_zero_raises_value_error(self):
        """Test that dividing by zero raises ValueError."""
        with pytest.raises(ValueError, match="Cannot divide by zero"):
            self.calc.divide(5, 0)

    def test_divide_by_zero_with_negative(self):
        """Test that dividing negative by zero raises ValueError."""
        with pytest.raises(ValueError, match="Cannot divide by zero"):
            self.calc.divide(-5, 0)

    def test_divide_zero_by_zero(self):
        """Test that dividing zero by zero raises ValueError."""
        with pytest.raises(ValueError, match="Cannot divide by zero"):
            self.calc.divide(0, 0)