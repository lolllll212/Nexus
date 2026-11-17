"""
Probabilistic Reasoning Engine

Bayesian inference, MCMC sampling, variational inference:
- Bayesian networks
- Markov chains
- MCMC sampling (MCMC, HMC, NUTS)
- Variational inference
- Probabilistic programming
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

try:
    import jax
    import jax.numpy as jnp
    from jax import grad, jit, vmap, random, lax
    import jax.scipy.stats as jstats
    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False

try:
    import numpyro
    import numpyro.distributions as dist
    from numpyro.infer import MCMC, NUTS, SVI, Trace_ELBO, Predictive
    from numpyro.infer.autoguide import AutoNormal, AutoDiagonalNormal
    NUMPYRO_AVAILABLE = True
except ImportError:
    NUMPYRO_AVAILABLE = False

try:
    import pyro
    import pyro.distributions as pdist
    from pyro.infer import SVI, Trace_ELBO, Predictive
    from pyro.infer.autoguide import AutoNormal, AutoDiagonalNormal
    PYRO_AVAILABLE = True
except ImportError:
    PYRO_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class Distribution:
    """Probability distribution wrapper."""
    name: str
    params: Dict[str, Any]
    samples: Optional[np.ndarray] = None


@dataclass
class BayesianNetwork:
    """Bayesian network structure."""
    nodes: Dict[str, Dict[str, Any]]  # name -> {parents, distribution, params}
    edges: List[Tuple[str, str]]  # (parent, child)
    
    def sample(self, n: int = 1) -> Dict[str, np.ndarray]:
        """Sample from the network."""
        # Topological sort
        from collections import deque
        in_degree = {node: 0 for node in self.nodes}
        for _, child in self.edges:
            in_degree[child] += 1
        
        queue = deque([n for n, d in in_degree.items() if d == 0])
        order = []
        while queue:
            node = queue.popleft()
            order.append(node)
            for _, child in self.edges:
                if child == node:
                    continue
                if node in [p for p, c in self.edges if c == child]:
                    in_degree[child] -= 1
                    if in_degree[child] == 0:
                        queue.append(child)
        
        samples = {}
        for _ in range(n):
            for node in order:
                node_info = self.nodes[node]
                parents = [p for p, c in self.edges if c == node]
                parent_vals = {p: samples[p][-1] for p in parents}
                # Sample from conditional distribution
                # Simplified
                samples[node] = np.random.randn()
        return samples
    
    def log_prob(self, evidence: Dict[str, Any]) -> float:
        """Compute log probability of evidence."""
        return 0.0  # Placeholder


class ProbabilisticEngine:
    """
    Probabilistic reasoning engine with multiple backends.
    
    Supports:
    - NumPyro (JAX-based, recommended)
    - Pyro (PyTorch-based)
    - Custom MCMC/VI
    """
    
    def __init__(self, backend: str = "auto"):
        self.backend = self._select_backend(backend)
        self.models: Dict[str, Callable] = {}
        self.guides: Dict[str, Callable] = {}
    
    def _select_backend(self, backend: str) -> str:
        if backend != "auto":
            return backend
        if NUMPYRO_AVAILABLE:
            return "numpyro"
        elif PYRO_AVAILABLE:
            return "pyro"
        return "custom"
    
    def define_model(self, name: str, model_fn: Callable):
        """Register a probabilistic model."""
        self.models[name] = model_fn
    
    def define_guide(self, name: str, guide_fn: Callable):
        """Register a variational guide."""
        self.guides[name] = guide_fn
    
    def sample(self, model_name: str, num_samples: int = 1000, 
               warmup: int = 100, **kwargs) -> Dict[str, np.ndarray]:
        """MCMC sampling using NUTS/HMC."""
        if self.backend == "numpyro" and NUMPYRO_AVAILABLE:
            return self._sample_numpyro(model_name, num_samples, warmup, **kwargs)
        elif self.backend == "pyro" and PYRO_AVAILABLE:
            return self._sample_pyro(model_name, num_samples, warmup, **kwargs)
        else:
            return self._sample_custom(model_name, num_samples, **kwargs)
    
    def _sample_numpyro(self, model_name: str, num_samples: int, 
                        warmup: int, **kwargs) -> Dict[str, np.ndarray]:
        """MCMC using NumPyro (JAX-based)."""
        import numpyro
        import numpyro.distributions as dist
        from numpyro.infer import MCMC, NUTS
        
        model = self.models[model_name]
        
        # NUTS sampler
        kernel = NUTS(model)
        mcmc = MCMC(kernel, num_warmup=warmup, num_samples=num_samples, **kwargs)
        
        # Run MCMC
        rng_key = random.PRNGKey(0)
        mcmc.run(rng_key)
        
        # Get samples
        samples = mcmc.get_samples()
        return {k: np.array(v) for k, v in samples.items()}
    
    def _sample_pyro(self, model_name: str, num_samples: int,
                     warmup: int, **kwargs) -> Dict[str, np.ndarray]:
        """MCMC using Pyro."""
        import pyro
        from pyro.infer import MCMC, NUTS
        
        model = self.models[model_name]
        
        kernel = NUTS(model)
        mcmc = MCMC(kernel, num_samples=num_samples, warmup_steps=warmup, **kwargs)
        mcmc.run()
        
        samples = mcmc.get_samples()
        return {k: np.array(v) for k, v in samples.items()}
    
    def _sample_custom(self, model_name: str, num_samples: int, 
                       **kwargs) -> Dict[str, np.ndarray]:
        """Custom MCMC implementation (Metropolis-Hastings)."""
        model = self.models[model_name]
        # Placeholder for custom MCMC
        return {}
    
    def variational_inference(self, model_name: str, guide_name: str,
                              num_steps: int = 10000, lr: float = 0.01,
                              **kwargs) -> Dict[str, Any]:
        """Variational inference (SVI)."""
        if self.backend == "numpyro" and NUMPYRO_AVAILABLE:
            return self._vi_numpyro(model_name, guide_name, num_steps, lr, **kwargs)
        elif self.backend == "pyro" and PYRO_AVAILABLE:
            return self._vi_pyro(model_name, guide_name, num_steps, lr, **kwargs)
        return {}
    
    def _vi_numpyro(self, model_name: str, guide_name: str,
                    num_steps: int, lr: float, **kwargs) -> Dict[str, Any]:
        """SVI using NumPyro."""
        import numpyro
        import numpyro.distributions as dist
        from numpyro.infer import SVI, Trace_ELBO
        from numpyro.infer.autoguide import AutoNormal
        
        model = self.models[model_name]
        
        if guide_name == "auto":
            guide = AutoNormal(model)
        else:
            guide = self.guides[guide_name]
        
        optimizer = numpyro.optim.Adam(lr)
        svi = SVI(model, guide, optimizer, Trace_ELBO())
        
        # Initialize
        rng_key = random.PRNGKey(0)
        svi_state = svi.init(rng_key)
        
        losses = []
        for i in range(num_steps):
            svi_state, loss = svi.update(svi_state, rng_key)
            losses.append(loss)
            
            if i % 1000 == 0:
                logger.info(f"SVI step {i}: loss = {loss:.4f}")
        
        # Get posterior samples
        params = guide.median(svi_state)
        return {"params": params, "losses": losses}
    
    def _vi_pyro(self, model_name: str, guide_name: str,
                 num_steps: int, lr: float, **kwargs) -> Dict[str, Any]:
        """SVI using Pyro."""
        import pyro
        from pyro.infer import SVI, Trace_ELBO
        from pyro.infer.autoguide import AutoNormal
        
        model = self.models[model_name]
        
        if guide_name == "auto":
            guide = AutoNormal(model)
        else:
            guide = self.guides[guide_name]
        
        optimizer = pyro.optim.Adam({"lr": lr})
        svi = SVI(model, guide, optimizer, Trace_ELBO())
        
        losses = []
        for i in range(num_steps):
            loss = svi.step()
            losses.append(loss)
            
            if i % 1000 == 0:
                logger.info(f"SVI step {i}: loss = {loss:.4f}")
        
        params = guide.median()
        return {"params": params, "losses": losses}
    
    def predict(self, model_name: str, posterior_samples: Dict[str, np.ndarray],
                num_predictions: int = 100) -> Dict[str, np.ndarray]:
        """Generate posterior predictive samples."""
        if self.backend == "numpyro" and NUMPYRO_AVAILABLE:
            import numpyro
            from numpyro.infer import Predictive
            
            model = self.models[model_name]
            predictive = Predictive(model, posterior_samples)
            
            rng_key = random.PRNGKey(1)
            predictions = predictive(rng_key, num_predictions)
            return {k: np.array(v) for k, v in predictions.items()}
        
        elif self.backend == "pyro" and PYRO_AVAILABLE:
            from pyro.infer import Predictive
            
            model = self.models[model_name]
            predictive = Predictive(model, posterior_samples)
            predictions = predictive(num_predictions)
            return {k: np.array(v) for k, v in predictions.items()}
        
        return {}
    
    def infer(self, model_name: str, evidence: Dict[str, Any],
              method: str = "mcmc", **kwargs) -> Dict[str, np.ndarray]:
        """Perform inference with evidence."""
        if self.backend == "numpyro" and NUMPYRO_AVAILABLE:
            import numpyro
            from numpyro.infer import MCMC, NUTS
            from numpyro.handlers import condition
            
            model = self.models[model_name]
            conditioned_model = condition(model, evidence)
            
            kernel = NUTS(conditioned_model)
            mcmc = MCMC(kernel, **kwargs)
            rng_key = random.PRNGKey(0)
            mcmc.run(rng_key)
            
            samples = mcmc.get_samples()
            return {k: np.array(v) for k, v in samples.items()}
        
        return {}


class BayesianInference:
    """High-level Bayesian inference."""
    
    def __init__(self, engine: ProbabilisticEngine):
        self.engine = engine
    
    def estimate_parameters(self, model_name: str, data: np.ndarray,
                            prior: Dict[str, Any], 
                            method: str = "mcmc") -> Dict[str, Any]:
        """Estimate parameters from data."""
        # Define model with data
        def model(data):
            # Prior
            params = {}
            for name, dist in prior.items():
                params[name] = numpyro.sample(name, dist)
            
            # Likelihood
            numpyro.sample("obs", dist.Normal(params["mu"], params["sigma"]), obs=data)
        
        self.engine.define_model("temp_model", model)
        
        if method == "mcmc":
            samples = self.engine.sample("temp_model", num_samples=2000)
            return {"posterior_samples": samples}
        elif method == "vi":
            self.engine.define_guide("temp_model", "auto")
            result = self.engine.variational_inference("temp_model", "auto")
            return {"variational_params": result["params"]}
        
        return {}


# Convenience functions
def infer(model: Callable, evidence: Dict[str, Any], 
          method: str = "mcmc", **kwargs) -> Dict[str, np.ndarray]:
    """Convenience function for inference."""
    engine = ProbabilisticEngine()
    engine.define_model("temp", model)
    return engine.infer("temp", evidence, method, **kwargs)


def sample(model: Callable, num_samples: int = 1000, 
           warmup: int = 100, **kwargs) -> Dict[str, np.ndarray]:
    """Convenience function for sampling."""
    engine = ProbabilisticEngine()
    engine.define_model("temp", model)
    return engine.sample("temp", num_samples, warmup, **kwargs)


def variational_inference(model: Callable, guide: Callable = None,
                          num_steps: int = 10000, lr: float = 0.01,
                          **kwargs) -> Dict[str, Any]:
    """Convenience function for variational inference."""
    engine = ProbabilisticEngine()
    engine.define_model("temp", model)
    if guide:
        engine.define_guide("temp", guide)
    return engine.variational_inference("temp", "auto", num_steps, lr, **kwargs)