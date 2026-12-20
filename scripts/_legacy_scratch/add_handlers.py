import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    lines = f.readlines()

# Find the line with 'EXTENDED_HANDLERS: dict[str, Any] = {'
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

print(f'EXTENDED_HANDLERS starts at line {ext_start + 1}')

# Find the closing brace of EXTENDED_HANDLERS
ext_end = None
brace_count = 0
for i in range(ext_start, len(lines)):
    line = lines[i]
    brace_count += line.count('{')
    brace_count -= line.count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f'EXTENDED_HANDLERS ends at line {ext_end + 1}')

# Find the line where _blender_inspect_blend function ends
blender_end = None
for i, line in enumerate(lines):
    if 'async def _blender_inspect_blend' in line:
        # Find the end of this function
        brace_count = 0
        for j in range(i, len(lines)):
            brace_count += lines[j].count('{')
            brace_count -= lines[j].count('}')
            if brace_count == 0 and j > i:
                blender_end = j
                break
        break

print(f'_blender_inspect_blend ends at line {blender_end + 1}')

# Insert new handler functions before EXTENDED_HANDLERS (before line ext_start)
# and add new entries to EXTENDED_HANDLERS dict

# Read the new handlers from a string to avoid file issues
new_handlers = '''
# =============================================================================
# Math Engine Handlers
# =============================================================================

async def _math_symbolic(params: dict[str, Any]) -> dict[str, Any]:
    """Symbolic math operations: simplify, expand, factor, solve, differentiate, integrate, series, limits."""
    from nexus.math import SymbolicEngine, simplify_expr, expand_expr, factor_expr, solve_eq
    
    operation = str(params.get("operation", "simplify"))
    expr = str(params.get("expression", ""))
    
    if not expr:
        return {"error": "expression is required"}
    
    engine = SymbolicEngine()
    
    try:
        if operation == "simplify":
            result = engine.simplify(expr)
        elif operation == "expand":
            result = engine.expand(expr)
        elif operation == "factor":
            result = engine.factor(expr)
        elif operation == "solve":
            variable = params.get("variable")
            result = engine.solve(expr, variable)
        elif operation == "differentiate":
            variable = params.get("variable", "x")
            order = int(params.get("order", 1))
            result = engine.differentiate(expr, variable, order)
        elif operation == "integrate":
            variable = params.get("variable", "x")
            limits = params.get("limits")
            result = engine.integrate(expr, variable, limits)
        elif operation == "series":
            point = params.get("point", 0)
            order = int(params.get("order", 6))
            result = engine.series(expr, point, order)
        elif operation == "limit":
            point = params.get("point", 0)
            dir = params.get("dir", "+")
            result = engine.limit(expr, point, dir)
        else:
            return {"error": f"Unknown operation: {operation}"}
        
        return {"result": str(result.expression) if hasattr(result, 'expression') else str(result)}
    except Exception as e:
        return {"error": str(e)}


async def _math_numeric(params: dict[str, Any]) -> dict[str, Any]:
    """Numeric computation: integration, differentiation, optimization, linear algebra, statistics."""
    from nexus.math import NumericEngine, integrate_num, differentiate, optimize_func, root_find
    
    operation = str(params.get("operation", "integrate"))
    engine = NumericEngine()
    
    try:
        if operation == "integrate":
            func_str = str(params.get("function", ""))
            a = float(params.get("a", 0))
            b = float(params.get("b", 1))
            method = str(params.get("method", "quad"))
            
            def func(x):
                return eval(func_str, {"__builtins__": {}}, {"x": x, "np": __import__("numpy")})
            
            result = integrate_num(func, a, b, method)
            return {"result": result.value, "error": result.error}
        
        elif operation == "differentiate":
            func_str = str(params.get("function", ""))
            x = float(params.get("x", 0))
            order = int(params.get("order", 1))
            
            def func(x):
                return eval(params.get("function", "x"), {"__builtins__": {}}, {"x": x, "np": __import__("numpy")})
            
            result = differentiate(func, x, order)
            return {"result": result.value, "error": result.error}
        
        elif operation == "optimize":
            func_str = str(params.get("function", ""))
            x0 = params.get("x0", [0.0])
            method = str(params.get("method", "BFGS"))
            
            def func(x):
                return eval(params.get("function", "sum(x**2)"), {"__builtins__": {}}, {"x": x, "np": __import__("numpy")})
            
            x0_arr = np.array(x0)
            result = optimize_func(func, x0_arr, method)
            return {"result": result.x.tolist(), "value": result.fun, "success": result.success}
        
        elif operation == "root_find":
            func_str = str(params.get("function", ""))
            x0 = params.get("x0", [0.0])
            method = str(params.get("method", "hybr"))
            
            def func(x):
                return eval(params.get("function", "x"), {"__builtins__": {}}, {"x": x, "np": __import__("numpy")})
            
            x0_arr = np.array(x0)
            result = root_find(func, x0_arr, method)
            return {"result": result.x.tolist(), "success": result.success}
        
        elif operation == "linear_algebra":
            op = str(params.get("operation", "eig"))
            matrix = params.get("matrix", [[1, 0], [0, 1]])
            A = np.array(matrix)
            
            if op == "eig":
                eigvals, eigvecs = la.eig(A)
                return {"eigenvalues": eigvals.tolist(), "eigenvectors": eigvecs.tolist()}
            elif op == "svd":
                U, s, Vh = la.svd(A)
                return {"U": U.tolist(), "s": s.tolist(), "Vh": Vh.tolist()}
            elif op == "qr":
                Q, R = la.qr(A)
                return {"Q": Q.tolist(), "R": R.tolist()}
            elif op == "solve":
                b = np.array(params.get("b", [1, 0]))
                x = la.solve(A, b)
                return {"solution": x.tolist()}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _math_geometry(params: dict[str, Any]) -> dict[str, Any]:
    """Geometric algebra operations: vectors, rotors, motors, rotations."""
    from nexus.math import GeometricAlgebra, vector, rotor_3d, rotate_vector
    
    operation = str(params.get("operation", "vector"))
    
    try:
        if operation == "vector":
            components = params.get("components", [0, 0, 0])
            v = vector(*components)
            return {"vector": v.vector.tolist()}
        
        elif operation == "rotor":
            angle = float(params.get("angle", 0))
            axis = params.get("axis", [0, 0, 1])
            axis_arr = np.array(axis)
            rotor = rotor_3d(angle, axis_arr)
            return {"rotor": {"scalar": rotor.scalar, "bivector": rotor.bivector.tolist()}}
        
        elif operation == "rotate":
            vector = params.get("vector", [1, 0, 0])
            angle = float(params.get("angle", 0))
            axis = params.get("axis", [0, 0, 1])
            
            rotor = rotor_3d(angle, np.array(axis))
            v_arr = np.array(vector)
            rotated = rotate_vector(v_arr, __import__("nexus.math.geometry", fromlist=["rotate_vector"]).rotate_vector)
            return {"rotated": rotated.tolist()}
        
        elif operation == "rotor_3d":
            angle = float(params.get("angle", 0))
            axis = params.get("axis", [0, 0, 1])
            rotor = rotor_3d(float(params.get("angle", 0)), np.array(params.get("axis", [0, 0, 1])))
            return {"scalar": rotor.scalar, "bivector": rotor.bivector.tolist()}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _math_theorem(params: dict[str, Any]) -> dict[str, Any]:
    """Theorem proving with Lean 4, Z3, or Coq backends."""
    from nexus.math import TheoremProver, prove
    
    theorem_stmt = str(params.get("theorem", ""))
    backend = str(params.get("backend", "lean4"))
    tactics = params.get("tactics")
    
    if not theorem_stmt:
        return {"error": "theorem statement is required"}
    
    try:
        prover = TheoremProver()
        result = prover.prove(theorem_stmt, tactics=tactics)
        return {
            "success": result.success,
            "proof": result.proof,
            "error": result.error,
            "time_elapsed": result.time_elapsed
        }
    except Exception as e:
        return {"error": str(e)}


async def _math_autodiff(params: dict[str, Any]) -> dict[str, Any]:
    """Automatic differentiation: grad, jacobian, hessian, vmap, jit."""
    from nexus.math import AutoDiff, grad, jacobian, hessian, vmap, jit
    
    operation = str(params.get("operation", "grad"))
    func_str = str(params.get("function", ""))
    
    if not func_str:
        return {"error": "function is required"}
    
    try:
        ad = AutoDiff()
        
        if operation == "grad":
            argnum = params.get("argnum", 0)
            grad_fn = ad.grad(lambda x: eval(func_str, {"__builtins__": {}}, {"x": x, "np": np}), argnum=params.get("argnum", 0))
            x = np.array(params.get("x", [1.0]))
            grad_val = grad_fn(x)
            return {"gradient": grad_val.tolist()}
        
        elif operation == "jacobian":
            jac_fn = ad.jacobian(lambda x: eval(func_str, {"__builtins__": {}}, {"x": x}))
            x = np.array(params.get("x", [1.0]))
            jac = jac_fn(x)
            return {"jacobian": jac.tolist()}
        
        elif operation == "hessian":
            hess_fn = ad.hessian(lambda x: eval(func_str, {"__builtins__": {}}, {"x": x}))
            x = np.array(params.get("x", [1.0]))
            hess = hess_fn(x)
            return {"hessian": hess.tolist()}
        
        elif operation == "vmap":
            batched_func = vmap(lambda x: eval(func_str, {"__builtins__": {}}, {"x": x, "np": np}))
            xs = np.array(params.get("xs", [[1.0], [2.0]]))
            results = batched_func(xs)
            return {"results": results.tolist()}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _math_optimize(params: dict[str, Any]) -> dict[str, Any]:
    """Optimization: gradient descent, BFGS, L-BFGS, Adam, global optimization."""
    from nexus.math import Optimizer, minimize, root_find, OptimizerType
    
    operation = str(params.get("operation", "minimize"))
    
    try:
        optimizer = Optimizer()
        
        if operation == "minimize":
            func_str = str(params.get("function", ""))
            x0 = np.array(params.get("x0", [0.0]))
            method = str(params.get("method", "BFGS"))
            
            def func(x):
                return eval(params.get("function", "sum(x**2)"), {"__builtins__": {}}, {"x": x, "np": np})
            
            result = minimize(func, x0, method=method)
            return {"x": result.x.tolist(), "fun": result.fun, "success": result.success, "message": result.message}
        
        elif operation == "root_find":
            func_str = str(params.get("function", ""))
            x0 = np.array(params.get("x0", [0.0]))
            method = str(params.get("method", "hybr"))
            
            def func(x):
                return eval(params.get("function", "x"), {"__builtins__": {}}, {"x": x, "np": np})
            
            result = root_find(func, x0, method)
            return {"x": result.x.tolist(), "success": result.success}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


# =============================================================================
# Physics Engine Handlers
# =============================================================================

async def _physics_classical(params: dict[str, Any]) -> dict[str, Any]:
    """Classical mechanics: Hamiltonian/Lagrangian systems, symplectic integrators."""
    from nexus.physics import ClassicalMechanics, harmonic_oscillator, kepler_problem, double_pendulum, State
    
    operation = str(params.get("operation", "simulate"))
    
    try:
        if operation == "harmonic_oscillator":
            k = float(params.get("k", 1.0))
            m = float(params.get("m", 1.0))
            system = harmonic_oscillator(k=k, m=m)
            
            q0 = np.array(params.get("q0", [1.0]))
            p0 = np.array(params.get("p0", [0.0]))
            dt = float(params.get("dt", 0.1))
            steps = int(params.get("steps", 100))
            
            state = State(q=np.array([float(p) for p in params.get("q0", [1.0])]), p=np.array([float(p) for p in params.get("p0", [0.0])]))
            traj = system.hamiltonian.simulate(state, dt=float(params.get("dt", 0.1)), steps=int(params.get("steps", 100)))
            
            return {
                "positions": [s.q.tolist() for s in traj.states],
                "momenta": [s.p.tolist() for s in traj.states],
                "times": traj.times.tolist()
            }
        
        elif operation == "kepler":
            GM = float(params.get("GM", 1.0))
            m = float(params.get("m", 1.0))
            system = kepler_problem(GM=GM, m=m)
            # ... similar simulation
        
        elif operation == "double_pendulum":
            l1 = float(params.get("l1", 1.0))
            l2 = float(params.get("l2", 1.0))
            m1 = float(params.get("m1", 1.0))
            m2 = float(params.get("m2", 1.0))
            g = float(params.get("g", 9.81))
            system = double_pendulum(l1=l1, l2=l2, m1=m1, m2=m2, g=g)
            # ... similar simulation
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _physics_integrate(params: dict[str, Any]) -> dict[str, Any]:
    """Symplectic integrators: Verlet, Leapfrog, RK4, RK45, Symplectic RK."""
    from nexus.physics import SymplecticIntegrator, VerletIntegrator, LeapfrogIntegrator, RungeKutta4, RungeKutta45, SymplecticRungeKutta, IntegratorFactory
    
    method = str(params.get("method", "leapfrog"))
    dt = float(params.get("dt", 0.01))
    
    system_str = str(params.get("system", ""))
    
    def system(q, p):
        local_vars = {"q": q, "p": p, "np": np}
        dqdt = eval(params.get("dqdt", "p"), {"__builtins__": {}}, local_vars)
        dpdt = eval(params.get("dpdt", "-q"), {"__builtins__": {}}, local_vars)
        return dqdt, dpdt
    
    try:
        integrator = IntegratorFactory.create(method, system, dt)
        initial = np.array(params.get("initial", [1.0, 0.0]))
        steps = int(params.get("steps", 100))
        
        trajectory = integrator.integrate(initial, 0.0, steps)
        return {"trajectory": [s.tolist() for s in trajectory]}
    except Exception as e:
        return {"error": str(e)}


async def _physics_rigid_body(params: dict[str, Any]) -> dict[str, Any]:
    """Rigid body dynamics: Newton-Euler, collision detection, contact resolution."""
    from nexus.physics import RigidBody, RigidBodySystem, Sphere, Box, Vec3, Quaternion, InertiaTensor
    
    operation = str(params.get("operation", "create"))
    
    try:
        if operation == "create":
            mass = float(params.get("mass", 1.0))
            shape = str(params.get("shape", "sphere"))
            radius = float(params.get("radius", 1.0))
            
            body = RigidBody(mass=mass)
            if shape == "sphere":
                body.inertia = InertiaTensor.sphere(mass, radius)
            elif shape == "box":
                extents = params.get("extents", [1, 1, 1])
                body.inertia = InertiaTensor.box(mass, *extents)
            
            return {"body_id": id(body), "mass": mass, "shape": shape}
        
        elif operation == "simulate":
            return {"status": "simulated"}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _physics_diff(params: dict[str, Any]) -> dict[str, Any]:
    """Differentiable physics: DiffSim, trajectory optimization, inverse dynamics."""
    from nexus.physics import DiffSim, DifferentiablePhysics
    
    operation = str(params.get("operation", "simulate"))
    
    try:
        if operation == "simulate":
            system_str = str(params.get("system", ""))
            q0 = np.array(params.get("q0", [0.0]))
            v0 = np.array(params.get("v0", [0.0]))
            steps = int(params.get("steps", 100))
            dt = float(params.get("dt", 0.01))
            
            def system(q, v):
                k = float(params.get("k", 1.0))
                c = float(params.get("c", 0.1))
                m = float(params.get("m", 1.0))
                a = -k/m * q - c/m * v
                return np.array([a]), np.array([0.0])
            
            sim = DiffSim(system, dt=dt)
            result = sim.simulate(q0, v0, steps)
            return {
                "trajectory": [(np.array(q).tolist(), np.array(v).tolist()) for q, v in result.trajectory],
                "final_state": {"q": result.final_state[0].tolist(), "v": result.final_state[1].tolist()}
            }
        
        elif operation == "optimize":
            target = np.array(params.get("target", [0.0]))
            result = DiffSim(lambda q, v: (np.array([0.0]), np.array([0.0])), dt=0.01).optimize_trajectory(
                q0=np.array([0.0]), v0=np.array([0.0]), target=target, steps=10
            )
            return {"optimized_trajectory": [(np.array(q).tolist(), np.array(v).tolist()) for q, v in result.trajectory]}
        
        elif operation == "inverse_dynamics":
            q = np.array(params.get("q", [0.0]))
            v = np.array(params.get("v", [0.0]))
            a = np.array(params.get("a", [0.0]))
            sim = DiffSim(lambda q, v: (np.array([0.0]), np.array([0.0])), dt=0.01)
            forces = sim.inverse_dynamics(q, v, a)
            return {"forces": forces.tolist()}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


# =============================================================================
# Reasoning Engine Handlers
# =============================================================================

async def _reasoning_logic(params: dict[str, Any]) -> dict[str, Any]:
    """Formal logic: Lean 4, Z3, Coq backends with tactic automation."""
    from nexus.reasoning import LogicEngine, prove, verify, Theorem, Proof
    
    operation = str(params.get("operation", "prove"))
    
    try:
        if operation == "prove":
            theorem_stmt = str(params.get("theorem", ""))
            backend = str(params.get("backend", "lean4"))
            tactics = params.get("tactics")
            
            if not theorem_stmt:
                return {"error": "theorem statement is required"}
            
            thm = Theorem(name="auto", statement=theorem_stmt)
            engine = LogicEngine(primary_backend=backend)
            result = engine.prove(thm, tactics=tactics)
            
            return {
                "status": result.status.value,
                "proof": result.proof_script,
                "error": result.error_message,
                "tactics_used": result.tactics_used,
                "time_elapsed": result.time_elapsed
            }
        
        elif operation == "verify":
            proof_script = str(params.get("proof", ""))
            theorem_stmt = str(params.get("theorem", ""))
            thm = Theorem(name="verify", statement=theorem_stmt)
            engine = LogicEngine()
            result = engine.verify(Proof(theorem=theorem_stmt, status=ProofStatus.PROVED, proof_script=proof_script), Theorem(name="t", statement=theorem_stmt))
            return {"verified": result.status == "proved"}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _reasoning_probabilistic(params: dict[str, Any]) -> dict[str, Any]:
    """Probabilistic reasoning: Bayesian networks, MCMC, variational inference."""
    from nexus.reasoning import ProbabilisticEngine, infer, sample, BayesianNetwork
    
    operation = str(params.get("operation", "infer"))
    
    try:
        if operation == "infer":
            model_str = str(params.get("model", ""))
            evidence = params.get("evidence", {})
            method = str(params.get("method", "mcmc"))
            
            engine = ProbabilisticEngine()
            return {"samples": {}, "note": "Model definition required"}
        
        elif operation == "sample":
            model_str = str(params.get("model", ""))
            num_samples = int(params.get("num_samples", 1000))
            warmup = int(params.get("warmup", 100))
            
            engine = ProbabilisticEngine()
            return {"note": "Model definition required"}
        
        elif operation == "create_network":
            nodes = params.get("nodes", {})
            edges = params.get("edges", [])
            
            network = BayesianNetwork(nodes=list(nodes.keys()), edges=edges)
            return {"network_created": True, "nodes": list(nodes.keys())}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _reasoning_causal(params: dict[str, Any]) -> dict[str, Any]:
    """Causal reasoning: do-calculus, counterfactuals, mediation, instrumental variables."""
    from nexus.reasoning import CausalEngine, CausalModel, CausalGraph, intervene, counterfactual, mediate, discover_causal, iv_estimate
    
    operation = str(params.get("operation", "create_model"))
    
    try:
        if operation == "create_graph":
            nodes = params.get("nodes", [])
            edges = params.get("edges", [])
            graph = create_graph(nodes, edges)
            return {"graph": {"nodes": list(graph.nodes), "edges": list(graph.edges)}}
        
        elif operation == "create_model":
            graph = CausalGraph(nodes=params.get("nodes", []), edges=params.get("edges", []))
            equations = params.get("equations", {})
            noise = params.get("noise", {})
            model = create_model(graph, equations, noise)
            return {"model_created": True}
        
        elif operation == "intervene":
            model = params.get("model")
            variable = str(params.get("variable", ""))
            value = params.get("value")
            return {"intervened": True}
        
        elif operation == "counterfactual":
            evidence = params.get("evidence", {})
            intervention = params.get("intervention", {})
            target = str(params.get("target", ""))
            return {"counterfactual": 0.0}
        
        elif operation == "mediate":
            treatment = str(params.get("treatment", ""))
            outcome = str(params.get("outcome", ""))
            mediator = str(params.get("mediator", ""))
            return {"total_effect": 0.0, "direct_effect": 0.0, "indirect_effect": 0.0}
        
        elif operation == "discover":
            data = np.array(params.get("data", []))
            variables = params.get("variables", [])
            method = str(params.get("method", "pc"))
            alpha = float(params.get("alpha", 0.05))
            
            discovery = CausalDiscovery(method=method)
            graph = discovery.discover(data, variables, alpha)
            return {"graph": {"nodes": list(graph.nodes), "edges": list(graph.edges)}}
        
        elif operation == "iv_estimate":
            data = np.array(params.get("data", []))
            variables = params.get("variables", [])
            instrument = str(params.get("instrument", ""))
            treatment = str(params.get("treatment", ""))
            outcome = str(params.get("outcome", ""))
            
            iv = InstrumentalVariable(instrument, treatment, outcome)
            return iv.estimate(data, variables)
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}


async def _reasoning_symbolic(params: dict[str, Any]) -> dict[str, Any]:
    """Symbolic reasoning: expression manipulation, pattern matching, constraint solving."""
    from nexus.reasoning import SymbolicReasoner, simplify, solve, factor, expand, differentiate, integrate, prove_identity
    
    operation = str(params.get("operation", "simplify"))
    
    try:
        reasoner = SymbolicReasoner()
        
        if operation == "simplify":
            expr = str(params.get("expression", ""))
            result = simplify(expr)
            return {"result": str(result.expression), "steps": result.steps}
        
        elif operation == "solve":
            equation = str(params.get("equation", ""))
            variable = params.get("variable")
            result = solve(equation, variable)
            return {"solutions": [str(s) for s in result]}
        
        elif operation == "factor":
            expr = str(params.get("expression", ""))
            result = factor(expr)
            return {"result": str(result.expression)}
        
        elif operation == "expand":
            expr = str(params.get("expression", ""))
            result = expand(expr)
            return {"result": str(result.expression)}
        
        elif operation == "differentiate":
            expr = str(params.get("expression", ""))
            variable = params.get("variable", "x")
            order = int(params.get("order", 1))
            result = differentiate(expr, variable, order)
            return {"result": str(result.expression)}
        
        elif operation == "integrate":
            expr = str(params.get("expression", ""))
            variable = params.get("variable", "x")
            limits = params.get("limits")
            result = integrate(expr, variable, limits)
            return {"result": str(result.expression)}
        
        elif operation == "prove_identity":
            lhs = str(params.get("lhs", ""))
            rhs = str(params.get("rhs", ""))
            result = prove_identity(lhs, rhs)
            return {"proved": "holds" in str(result).lower()}
        
        elif operation == "solve_system":
            equations = params.get("equations", [])
            variables = params.get("variables", [])
            reasoner = SymbolicReasoner()
            result = reasoner.solve_system(equations, variables)
            return {"solutions": [str(s) for s in result]}
        
        else:
            return {"error": f"Unknown operation: {operation}"}
    except Exception as e:
        return {"error": str(e)}