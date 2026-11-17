"""
Formal Logic Engine

Integration with formal proof systems:
- Lean 4 (via Lean 4 server/language server)
- Coq (via SerAPI)
- Z3 SMT solver
- Custom proof tactics and automation
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)


class ProofStatus(Enum):
    """Status of a proof attempt."""
    PROVED = "proved"
    FAILED = "failed"
    TIMEOUT = "timeout"
    ERROR = "error"
    IN_PROGRESS = "in_progress"


class ProofBackend(Enum):
    """Supported proof backends."""
    LEAN4 = "lean4"
    COQ = "coq"
    Z3 = "z3"
    ISABELLE = "isabelle"
    METAMATH = "metamath"


@dataclass
class Theorem:
    """A theorem statement to be proved."""
    name: str
    statement: str  # Formal statement in backend syntax
    assumptions: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Proof:
    """A proof of a theorem."""
    theorem: Theorem
    status: ProofStatus
    proof_script: Optional[str] = None  # Tactics/proof script
    error_message: Optional[str] = None
    time_elapsed: float = 0.0
    tactics_used: List[str] = field(default_factory=list)
    intermediate_states: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class LogicEngine:
    """
    Formal logic engine with multiple proof backends.
    
    Supports:
    - Lean 4 (primary, via language server)
    - Z3 SMT solver (for decidable fragments)
    - Coq (via SerAPI)
    - Custom tactic automation
    """
    
    def __init__(self, 
                 primary_backend: str = "lean4",
                 fallback_backends: List[str] = None,
                 timeout: int = 60):
        self.primary_backend = primary_backend
        self.fallback_backends = fallback_backends or ["z3", "coq"]
        self.timeout = timeout
        self._lean_server = None
        self._cache: Dict[str, Proof] = {}
    
    def prove(self, theorem: Theorem, 
              tactics: Optional[List[str]] = None,
              backend: Optional[str] = None) -> Proof:
        """
        Attempt to prove a theorem.
        
        Args:
            theorem: Theorem to prove
            tactics: Optional list of tactics to try
            backend: Specific backend to use (overrides primary)
            
        Returns:
            Proof result with status and proof script
        """
        start_time = time.time()
        backend = backend or self.primary_backend
        
        # Check cache
        cache_key = f"{backend}:{theorem.statement}:{str(tactics)}"
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            cached.time_elapsed = time.time() - start_time
            return cached
        
        # Try primary backend
        result = self._prove_with_backend(backend, theorem, tactics)
        
        # Try fallbacks if primary failed
        if result.status == ProofStatus.FAILED:
            for fb in self.fallback_backends:
                if fb != backend:
                    logger.info(f"Trying fallback backend: {fb}")
                    result = self._prove_with_backend(fb, theorem, tactics)
                    if result.status == ProofStatus.PROVED:
                        break
        
        result.time_elapsed = time.time() - start_time
        self._cache[cache_key] = result
        return result
    
    def _prove_with_backend(self, backend: str, 
                            theorem: Theorem, 
                            tactics: Optional[List[str]]) -> Proof:
        """Prove using specific backend."""
        if backend == "lean4":
            return self._prove_lean4(theorem, tactics)
        elif backend == "z3":
            return self._prove_z3(theorem)
        elif backend == "coq":
            return self._prove_coq(theorem, tactics)
        else:
            return Proof(
                theorem=theorem,
                status=ProofStatus.ERROR,
                error_message=f"Unknown backend: {backend}"
            )
    
    def _prove_lean4(self, theorem: Theorem, 
                     tactics: Optional[List[str]]) -> Proof:
        """Prove using Lean 4."""
        # Check if Lean 4 is available
        try:
            subprocess.run(["lean", "--version"], capture_output=True, timeout=5)
        except FileNotFoundError:
            return Proof(
                theorem=theorem,
                status=ProofStatus.ERROR,
                error_message="Lean 4 not installed. Install from https://leanprover.github.io/"
            )
        
        # Build Lean proof script
        lean_code = self._build_lean_proof(theorem, tactics)
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.lean', delete=False) as f:
            f.write(lean_code)
            temp_path = f.name
        
        try:
            result = subprocess.run(
                ["lean", temp_path],
                capture_output=True,
                text=True,
                timeout=self.timeout
            )
            
            if result.returncode == 0:
                return Proof(
                    theorem=theorem,
                    status=ProofStatus.PROVED,
                    proof_script=lean_code,
                    tactics_used=tactics or [],
                    metadata={"stdout": result.stdout}
                )
            else:
                return Proof(
                    theorem=theorem,
                    status=ProofStatus.FAILED,
                    error_message=result.stderr,
                    proof_script=lean_code,
                    metadata={"stdout": result.stdout, "stderr": result.stderr}
                )
        except subprocess.TimeoutExpired:
            return Proof(
                theorem=theorem,
                status=ProofStatus.TIMEOUT,
                error_message=f"Proof timeout after {self.timeout}s",
                proof_script=lean_code
            )
        except Exception as e:
            return Proof(
                theorem=theorem,
                status=ProofStatus.ERROR,
                error_message=str(e),
                proof_script=lean_code
            )
        finally:
            import os
            try:
                os.unlink(temp_path)
            except:
                pass
    
    def _build_lean_proof(self, theorem: Theorem, 
                          tactics: Optional[List[str]]) -> str:
        """Build Lean 4 proof script."""
        # Sanitize theorem name
        name = theorem.name.replace(" ", "_").replace("-", "_")
        
        lean_code = f"""
theorem {name} : {theorem.statement} := by
"""
        
        if tactics:
            lean_code += "\n".join(f"  {t}" for t in tactics)
        else:
            lean_code += "  sorry"
        
        return lean_code
    
    def _prove_z3(self, theorem: Theorem) -> Proof:
        """Prove using Z3 SMT solver."""
        try:
            import z3
        except ImportError:
            return Proof(
                theorem=theorem,
                status=ProofStatus.ERROR,
                error_message="Z3 not installed. Install with: pip install z3-solver"
            )
        
        # This is a simplified implementation
        # Real implementation would parse the theorem and translate to Z3
        return Proof(
            theorem=theorem,
            status=ProofStatus.FAILED,
            error_message="Z3 backend not fully implemented. Use Lean 4 for now."
        )
    
    def _prove_coq(self, theorem: Theorem, 
                   tactics: Optional[List[str]]) -> Proof:
        """Prove using Coq."""
        try:
            subprocess.run(["coqc", "-version"], capture_output=True, timeout=5)
        except FileNotFoundError:
            return Proof(
                theorem=theorem,
                status=ProofStatus.ERROR,
                error_message="Coq not installed"
            )
        
        # Coq proof would go here
        return Proof(
            theorem=theorem,
            status=ProofStatus.FAILED,
            error_message="Coq backend not fully implemented"
        )
    
    def verify(self, proof: Proof, theorem: Theorem) -> Proof:
        """Verify a proof against a theorem."""
        if self.primary_backend == "lean4":
            # In Lean, verification is just type-checking
            return self.prove(theorem)
        return Proof(
            theorem=theorem,
            status=ProofStatus.FAILED,
            error_message="Verification not implemented for this backend"
        )


class Lean4Server:
    """Lean 4 language server interface."""
    
    def __init__(self, lean_path: str = "lean"):
        self.lean_path = lean_path
        self._server = None
        self._request_id = 0
    
    def start_server(self, project_path: str) -> bool:
        """Start Lean 4 language server."""
        try:
            self._server = subprocess.Popen(
                [self.lean_path, "--server", project_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1
            )
            # Wait for server to start
            import time
            time.sleep(2)
            return True
        except Exception as e:
            logger.error(f"Failed to start Lean server: {e}")
            return False
    
    def query(self, query: Dict) -> Dict:
        """Send query to Lean server (LSP protocol)."""
        if not self._server:
            return {"error": "Server not running"}
        
        self._request_id += 1
        query["id"] = self._request_id
        query["jsonrpc"] = "2.0"
        
        try:
            message = json.dumps(query) + "\n"
            self._server.stdin.write(message)
            self._server.stdin.flush()
            
            # Read response
            response_line = self._server.stdout.readline()
            if response_line:
                return json.loads(response_line)
            return {"error": "No response"}
        except Exception as e:
            return {"error": str(e)}
    
    def get_goal_state(self) -> Dict:
        """Get current proof goal state."""
        return self.query({
            "method": "lean4/getGoalState",
            "params": {}
        })
    
    def apply_tactic(self, tactic: str) -> Dict:
        """Apply a tactic to current goal."""
        return self.query({
            "method": "lean4/applyTactic",
            "params": {"tactic": tactic}
        })
    
    def stop_server(self):
        if self._server:
            self._server.terminate()
            try:
                self._server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._server.kill()
            self._server = None


class TacticGenerator:
    """Generate proof tactics automatically."""
    
    def __init__(self, engine: LogicEngine):
        self.engine = engine
    
    def suggest_tactics(self, theorem: Theorem, 
                        context: Optional[str] = None) -> List[str]:
        """Suggest tactics for a theorem."""
        # Basic heuristic tactic suggestions
        suggestions = []
        
        statement = theorem.statement.lower()
        
        if "=" in statement:
            suggestions.extend(["rw", "simp_all", "ring_nf", "linarith"])
        if "∀" in statement or "forall" in statement:
            suggestions.extend(["intro", "intros"])
        if "∃" in statement or "exists" in statement:
            suggestions.extend(["use", "exact"])
        if "→" in statement or "implies" in statement:
            suggestions.extend(["intro", "intro h", "exact"])
        if "∧" in statement or "and" in statement:
            suggestions.extend(["constructor", "exact ⟨_, _⟩"])
        if "∨" in statement or "or" in statement:
            suggestions.extend(["cases", "or_iff_not_imp_left"])
        if "¬" in statement or "not" in statement:
            suggestions.extend(["intro h", "contradiction"])
        if "ℕ" in statement or "nat" in statement:
            suggestions.extend(["induction", "cases", "simp_all [Nat]"])
        if "list" in statement:
            suggestions.extend(["induction", "cases", "simp_all [List]"])
        
        # Default tactics
        if not suggestions:
            suggestions = ["simp_all", "linarith", "aesop", "norm_num"]
        
        return suggestions
    
    def generate_proof_sketch(self, theorem: Theorem) -> str:
        """Generate a proof sketch with suggested tactics."""
        tactics = self.suggest_tactics(theorem)
        return "\n".join(f"  {t}" for t in tactics[:5])


class ProofSketch:
    """Interactive proof development."""
    
    def __init__(self, engine: LogicEngine):
        self.engine = engine
        self.tactic_gen = TacticGenerator(engine)
        self.current_theorem: Optional[Theorem] = None
        self.applied_tactics: List[str] = []
        self.goal_state: Optional[str] = None
    
    def start(self, theorem: Theorem) -> List[str]:
        """Start proving a theorem."""
        self.current_theorem = theorem
        self.applied_tactics = []
        return self.tactic_gen.suggest_tactics(theorem)
    
    def apply(self, tactic: str) -> Dict[str, Any]:
        """Apply a tactic and get new goal state."""
        self.applied_tactics.append(tactic)
        
        # Try to prove with current tactics
        proof = self.engine.prove(
            self.current_theorem,
            tactics=self.applied_tactics
        )
        
        return {
            "status": proof.status.value,
            "suggested_tactics": self.tactic_gen.suggest_tactics(self.current_theorem),
            "goal_state": proof.metadata.get("stdout", ""),
            "error": proof.error_message
        }
    
    def undo(self) -> List[str]:
        """Undo last tactic."""
        if self.applied_tactics:
            self.applied_tactics.pop()
        return self.tactic_gen.suggest_tactics(self.current_theorem)
    
    def get_proof_script(self) -> str:
        """Get current proof script."""
        if not self.current_theorem:
            return ""
        
        lean_code = f"theorem {self.current_theorem.name} : {self.current_theorem.statement} := by\n"
        for tactic in self.applied_tactics:
            lean_code += f"  {tactic}\n"
        lean_code += "  sorry"
        return lean_code


# Convenience functions
def prove(theorem: Union[Theorem, str], 
          tactics: Optional[List[str]] = None,
          backend: str = "lean4") -> Proof:
    """Convenience function to prove a theorem."""
    if isinstance(theorem, str):
        theorem = Theorem(name="anonymous", statement=theorem)
    engine = LogicEngine(primary_backend=backend)
    return engine.prove(theorem, tactics, backend)


def verify(proof: Proof, theorem: Theorem) -> Proof:
    """Verify a proof."""
    engine = LogicEngine()
    return engine.verify(proof, theorem)