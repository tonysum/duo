"""Parameter range definition for optimization.

Separated to avoid circular imports.
"""

from dataclasses import dataclass


@dataclass
class ParameterRange:
    """Define a parameter range for optimization."""
    name: str
    start: float
    stop: float
    step: float
    param_type: type = float  # int or float
    
    def values(self) -> list:
        """Generate all values in the range."""
        result = []
        current = self.start
        while current <= self.stop:
            if self.param_type == int:
                result.append(int(current))
            else:
                result.append(round(current, 6))
            current += self.step
        return result
    
    def __len__(self) -> int:
        return len(self.values())
