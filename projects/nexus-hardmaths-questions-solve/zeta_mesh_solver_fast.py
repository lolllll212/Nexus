import numpy as np
import heapq
import time
import random
from typing import List, Tuple, Dict, Set, Optional
from dataclasses import dataclass, field
from collections import defaultdict, deque

# ============================================================
# SECTION 1: XYLOSIAN ARITHMETIC
# ============================================================

def star_plus(a: float, b: float) -> float:
    """Xylosian Star-Plus operation: a (+) b = a + b + floor(|a * b|)^2"""
    return a + b + (int(abs(a * b))) ** 2

# ============================================================
# SECTION 2: CHAOTIC SPACE GENERATION (S^4 HYPERSPHERE)
# ============================================================

def tent_map_sequence(n: int, mu: float = 1.999, x0: float = 0.332) -> np.ndarray:
    """Generate sequence from scaled tent map."""
    seq = np.zeros(n)
    x = x0
    for i in range(n):
        if x < 0.5:
            x = mu * x
        else:
            x = mu * (1 - x)
        seq[i] = x
    return seq

def generate_hypersphere_nodes(n: int = 1000, dim: int = 5, mu: float = 1.999, x0: float = 0.332) -> np.ndarray:
    """
    Generate N nodes on 5D unit hypersphere S^4 using sequential tent map outputs.
    Each node gets 5 coordinates from the chaotic sequence, then normalized to unit norm.
    """
    total_coords = n * dim
    chaotic_seq = tent_map_sequence(total_coords, mu, x0)
    nodes = chaotic_seq.reshape(n, dim)
    
    # Normalize each node to lie exactly on S^4 (unit hypersphere)
    norms = np.linalg.norm(nodes, axis=1, keepdims=True)
    nodes = nodes / norms
    
    # Verify all norms are 1.0
    assert np.allclose(np.linalg.norm(nodes, axis=1), 1.0, atol=1e-10), "Nodes not on unit hypersphere"
    
    return nodes

# ============================================================
# SECTION 3: VECTORIZED GEODESIC DISTANCE & EDGE WEIGHTS
# ============================================================

def compute_all_geodesic_distances(nodes: np.ndarray) -> np.ndarray:
    """
    Vectorized computation of all pairwise geodesic distances.
    Returns N x N matrix where dist[i,j] = arccos(clip(dot(nodes[i], nodes[j]), -1, 1))
    Diagonal set to large value (not inf) to avoid issues.
    """
    dots = nodes @ nodes.T
    dots = np.clip(dots, -1.0, 1.0)
    dists = np.arccos(dots)
    np.fill_diagonal(dists, 10.0)  # Large value instead of inf
    return dists

def compute_all_edge_weights(nodes: np.ndarray, geodesic_dists: np.ndarray) -> np.ndarray:
    """
    Vectorized computation of all directed edge weights.
    Weight(A->B) = d_g(A,B) (+) (A_x1 * B_x5)
    """
    coord_products = np.outer(nodes[:, 0], nodes[:, 4])
    abs_prod = np.abs(geodesic_dists * coord_products)
    # Handle large values (diagonal) to avoid overflow
    abs_prod = np.clip(abs_prod, 0, 1e10)
    floor_sq = np.floor(abs_prod).astype(np.int64) ** 2
    weights = geodesic_dists + coord_products + floor_sq
    np.fill_diagonal(weights, 1e10)  # Large value instead of inf
    return weights

# ============================================================
# SECTION 4: OPTIMIZED GRAPH CONSTRUCTION WITH THRESHOLD SCALING
# ============================================================

@dataclass
class ZetaMesh:
    """The hyper-sparse directed topology (anisotropic digraph)."""
    nodes: np.ndarray
    threshold: float
    geodesic_dists: np.ndarray
    edge_weights: np.ndarray
    adjacency: Dict[int, Dict[int, float]] = field(default_factory=dict)
    edge_count: int = 0
    _adjacency_list: List[List[int]] = field(default_factory=list)
    
    def __post_init__(self):
        self.n = len(self.nodes)
        self.build_graph()
    
    def build_graph(self):
        """Build directed graph with current threshold using precomputed matrices."""
        self.adjacency = {i: {} for i in range(self.n)}
        self._adjacency_list = [[] for _ in range(self.n)]
        self.edge_count = 0
        
        mask = self.geodesic_dists < self.threshold
        rows, cols = np.where(mask)
        for u, v in zip(rows, cols):
            w = self.edge_weights[u, v]
            if w < 1e9:  # Skip diagonal/invalid edges
                self.adjacency[u][v] = float(w)
                self._adjacency_list[u].append(v)
                self.edge_count += 1
    
    def has_path(self, start: int, goal: int) -> bool:
        """Check if path exists using BFS."""
        visited = np.zeros(self.n, dtype=bool)
        queue = deque([start])
        visited[start] = True
        
        while queue:
            u = queue.popleft()
            if u == goal:
                return True
            for v in self._adjacency_list[u]:
                if not visited[v]:
                    visited[v] = True
                    queue.append(v)
        return False
    
    def shortest_path_length(self, start: int, goal: int) -> int:
        """Return number of edges in shortest path (unweighted BFS)."""
        visited = np.full(self.n, -1, dtype=int)
        queue = deque([start])
        visited[start] = 0
        
        while queue:
            u = queue.popleft()
            if u == goal:
                return visited[u]
            for v in self._adjacency_list[u]:
                if visited[v] == -1:
                    visited[v] = visited[u] + 1
                    queue.append(v)
        return -1
    
    def remove_edges(self, edges: List[Tuple[int, int]]):
        """Permanently delete edges."""
        for u, v in edges:
            if v in self.adjacency[u]:
                del self.adjacency[u][v]
                self._adjacency_list[u].remove(v)
                self.edge_count -= 1
    
    def get_all_edges(self) -> List[Tuple[int, int]]:
        """Return all directed edges as (u, v) pairs."""
        edges = []
        for u in range(self.n):
            for v in self._adjacency_list[u]:
                edges.append((u, v))
        return edges
    
    def get_outgoing_edges(self, u: int) -> List[Tuple[int, float]]:
        """Get outgoing edges from node u as (v, weight) pairs."""
        return [(v, self.adjacency[u][v]) for v in self._adjacency_list[u]]

def find_valid_threshold(nodes: np.ndarray, geodesic_dists: np.ndarray, edge_weights: np.ndarray,
                         start: int = 0, goal: int = 999, 
                         initial_threshold: float = 0.15, min_path_length: int = 5) -> Tuple[float, ZetaMesh]:
    """
    Anti-Trivialization Safe Loop: Increment threshold by 0.01 until
    a valid multi-hop path of length >= 5 edges exists.
    Uses linear search with early exit for reliability.
    """
    threshold = initial_threshold
    max_threshold = 3.14  # Max geodesic on S^4 is pi ~ 3.14
    
    while threshold <= max_threshold:
        mesh = ZetaMesh(nodes, threshold, geodesic_dists, edge_weights)
        
        if mesh.has_path(start, goal):
            path_len = mesh.shortest_path_length(start, goal)
            direct_edge = goal in mesh.adjacency[start]
            
            if not direct_edge and path_len >= min_path_length:
                return threshold, mesh
        
        threshold += 0.01
    
    # If no threshold found with min_path_length, try without that constraint
    threshold = initial_threshold
    while threshold <= max_threshold:
        mesh = ZetaMesh(nodes, threshold, geodesic_dists, edge_weights)
        
        if mesh.has_path(start, goal):
            path_len = mesh.shortest_path_length(start, goal)
            direct_edge = goal in mesh.adjacency[start]
            
            if not direct_edge:
                return threshold, mesh
        
        threshold += 0.01
    
    raise RuntimeError("No valid threshold found")

# ============================================================
# SECTION 5: OPTIMIZED APPROXIMATE BETWEENNESS CENTRALITY (BRANDES k=10)
# ============================================================

def approximate_edge_betweenness(mesh: ZetaMesh, k: int = 10, seed: int = 42) -> Dict[Tuple[int, int], float]:
    """
    Brandes' algorithm for edge betweenness centrality with randomized source sampling.
    Returns dict mapping (u, v) -> centrality score.
    Uses k=10 source nodes for O(k(E + V log V)) complexity instead of O(V^3).
    Optimized with early termination and efficient data structures.
    """
    random.seed(seed)
    n = mesh.n
    edges = mesh.get_all_edges()
    
    if not edges:
        return {}
    
    # Sample k source nodes
    sources = random.sample(range(n), min(k, n))
    
    # Initialize centrality for all edges
    centrality = {edge: 0.0 for edge in edges}
    
    for s in sources:
        # Single-source shortest paths (Dijkstra with Xylosian weights)
        dist = np.full(n, np.inf)
        dist[s] = 0.0
        pred = [[] for _ in range(n)]
        sigma = np.zeros(n)
        sigma[s] = 1.0
        
        pq = [(0.0, s)]
        visited = np.zeros(n, dtype=bool)
        visited_order = []
        
        while pq:
            d, u = heapq.heappop(pq)
            if visited[u]:
                continue
            visited[u] = True
            visited_order.append(u)
            
            if d > dist[u]:
                continue
            
            for v, w in mesh.get_outgoing_edges(u):
                if w <= 0 or w >= 1e9:
                    continue
                new_dist = d + w
                if new_dist < dist[v]:
                    dist[v] = new_dist
                    heapq.heappush(pq, (new_dist, v))
                    pred[v] = [u]
                    sigma[v] = sigma[u]
                elif abs(new_dist - dist[v]) < 1e-10:
                    pred[v].append(u)
                    sigma[v] += sigma[u]
        
        # Accumulation phase
        delta = np.zeros(n)
        for w in reversed(visited_order):
            for v in pred[w]:
                if sigma[w] > 0:
                    c = (sigma[v] / sigma[w]) * (1 + delta[w])
                    edge = (v, w)
                    if edge in centrality:
                        centrality[edge] += c
                    delta[v] += c
    
    norm_factor = 1.0 / len(sources)
    for edge in centrality:
        centrality[edge] *= norm_factor
    
    return centrality

def warden_deletes_top3(mesh: ZetaMesh, k: int = 10) -> List[Tuple[int, int]]:
    """
    Warden subroutine: Identifies and deletes TOP 3 directed edges
    with highest edge betweenness centrality.
    Returns list of deleted edges.
    """
    centrality = approximate_edge_betweenness(mesh, k=k)
    
    if not centrality:
        return []
    
    sorted_edges = sorted(centrality.items(), key=lambda x: x[1], reverse=True)
    top3 = [edge for edge, _ in sorted_edges[:3]]
    
    mesh.remove_edges(top3)
    return top3

# ============================================================
# SECTION 6: DYNAMIC LOOK-AHEAD A* SEARCH
# ============================================================

def heuristic(u: int, goal: int, nodes: np.ndarray) -> float:
    """Admissible heuristic: geodesic distance (underestimates true cost)."""
    dot = np.clip(np.dot(nodes[u], nodes[goal]), -1.0, 1.0)
    return np.arccos(dot)

def a_star_search(mesh: ZetaMesh, start: int, goal: int, nodes: np.ndarray) -> Tuple[List[int], float]:
    """
    A* search on current graph topology.
    Returns (path, total_cost) or ([], inf) if no path.
    """
    open_set = [(heuristic(start, goal, nodes), 0.0, start, [start])]
    g_score = {start: 0.0}
    visited = set()
    
    while open_set:
        f, g, u, path = heapq.heappop(open_set)
        
        if u == goal:
            return path, g
        
        if u in visited:
            continue
        visited.add(u)
        
        for v, w in mesh.get_outgoing_edges(u):
            if w <= 0 or w >= 1e9:
                continue
            tentative_g = g + w
            if tentative_g < g_score.get(v, float('inf')):
                g_score[v] = tentative_g
                f_score = tentative_g + heuristic(v, goal, nodes)
                heapq.heappush(open_set, (f_score, tentative_g, v, path + [v]))
    
    return [], float('inf')

def dynamic_lookahead_router(mesh: ZetaMesh, start: int, goal: int, nodes: np.ndarray, 
                              k_centrality: int = 10) -> Tuple[List[int], float, int, float]:
    """
    Real-time look-ahead router that:
    1. At step 0: Warden deletes top 3 edges
    2. Plans path with A*
    3. Takes one hop
    4. Warden deletes top 3 edges again
    5. Re-evaluates global topology and replans
    6. Repeats until goal reached or disconnected
    
    Returns: (final_trajectory, total_cost, total_edges_erased, computation_time)
    """
    start_time = time.perf_counter()
    current = start
    trajectory = [current]
    total_cost = 0.0
    total_erased = 0
    
    # Step 0: Warden acts BEFORE first move
    deleted = warden_deletes_top3(mesh, k=k_centrality)
    total_erased += len(deleted)
    
    if not mesh.has_path(current, goal):
        return [], float('inf'), total_erased, time.perf_counter() - start_time
    
    while current != goal:
        path, cost = a_star_search(mesh, current, goal, nodes)
        
        if not path or len(path) < 2:
            return [], float('inf'), total_erased, time.perf_counter() - start_time
        
        next_node = path[1]
        edge_weight_val = mesh.adjacency[current].get(next_node, 0)
        
        if edge_weight_val <= 0 or edge_weight_val >= 1e9:
            return [], float('inf'), total_erased, time.perf_counter() - start_time
        
        total_cost += edge_weight_val
        current = next_node
        trajectory.append(current)
        
        if current == goal:
            break
        
        deleted = warden_deletes_top3(mesh, k=k_centrality)
        total_erased += len(deleted)
        
        if not mesh.has_path(current, goal):
            return [], float('inf'), total_erased, time.perf_counter() - start_time
    
    comp_time = time.perf_counter() - start_time
    return trajectory, total_cost, total_erased, comp_time

# ============================================================
# SECTION 7: MAIN EXECUTION
# ============================================================

def main():
    print("=" * 70)
    print("ZETA-MESH SOLVER -- QUANTUM COLLAPSE PHASE 2 (FAST)")
    print("=" * 70)
    
    N = 1000
    DIM = 5
    MU = 1.999
    X0 = 0.332
    START = 0
    GOAL = 999
    INITIAL_THRESHOLD = 0.15
    MIN_PATH_LENGTH = 5
    K_CENTRALITY = 10  # Reduced for speed
    
    print(f"\n[1/5] Generating {N} nodes on S^{DIM-1} hypersphere...")
    t0 = time.perf_counter()
    nodes = generate_hypersphere_nodes(N, DIM, MU, X0)
    print(f"    Done in {time.perf_counter() - t0:.3f}s")
    print(f"    Node norms: mean={np.mean(np.linalg.norm(nodes, axis=1)):.10f}, std={np.std(np.linalg.norm(nodes, axis=1)):.10f}")
    
    print(f"\n[2/5] Precomputing all pairwise geodesic distances and edge weights...")
    t0 = time.perf_counter()
    geodesic_dists = compute_all_geodesic_distances(nodes)
    edge_weights = compute_all_edge_weights(nodes, geodesic_dists)
    print(f"    Done in {time.perf_counter() - t0:.3f}s")
    print(f"    Geodesic distance range: [{np.min(geodesic_dists):.6f}, {np.max(geodesic_dists):.6f}]")
    print(f"    Edge weight range: [{np.min(edge_weights):.6f}, {np.max(edge_weights):.6f}]")
    
    print(f"\n[3/5] Finding valid threshold (anti-trivialization loop)...")
    t0 = time.perf_counter()
    final_threshold, mesh = find_valid_threshold(
        nodes, geodesic_dists, edge_weights, START, GOAL, INITIAL_THRESHOLD, MIN_PATH_LENGTH
    )
    print(f"    Done in {time.perf_counter() - t0:.3f}s")
    print(f"    Final threshold: {final_threshold:.2f}")
    print(f"    Initial edge count: {mesh.edge_count}")
    print(f"    Shortest path length (unweighted): {mesh.shortest_path_length(START, GOAL)} edges")
    
    path_len = mesh.shortest_path_length(START, GOAL)
    assert path_len >= MIN_PATH_LENGTH, f"Path length {path_len} < {MIN_PATH_LENGTH}"
    print(f"    Path length >= {MIN_PATH_LENGTH} confirmed")
    
    print(f"\n[4/5] Initializing Warden (k={K_CENTRALITY} approximate centrality)...")
    print(f"    Approximate betweenness centrality with randomized source sampling")
    
    print(f"\n[5/5] Executing dynamic look-ahead routing...")
    t0 = time.perf_counter()
    trajectory, total_cost, total_erased, comp_time = dynamic_lookahead_router(
        mesh, START, GOAL, nodes, K_CENTRALITY
    )
    print(f"    Done in {comp_time:.3f}s")
    
    print(f"\n[6/6] Verifying trajectory...")
    verify_mesh = ZetaMesh(nodes, final_threshold, geodesic_dists, edge_weights)
    valid = True
    verify_cost = 0.0
    for i in range(len(trajectory) - 1):
        u, v = trajectory[i], trajectory[i+1]
        if v not in verify_mesh.adjacency[u]:
            valid = False
            break
        verify_cost += verify_mesh.adjacency[u][v]
    
    print(f"    Trajectory valid in original graph: {valid}")
    print(f"    Cost verification: {abs(total_cost - verify_cost) < 1e-6}")
    
    status = "SAFE ENTRY" if trajectory and trajectory[-1] == GOAL else "SELF-DESTRUCT"
    
    print("\n" + "=" * 70)
    print("SECTION 1: TOPOLOGICAL DIAGNOSTIC")
    print("=" * 70)
    print(f"Final Threshold Used:     {final_threshold:.2f}")
    print(f"Initial Edge Count:       {mesh.edge_count}")
    print(f"Shortest Path Length:     {path_len} edges (>= {MIN_PATH_LENGTH} confirmed)")
    print(f"Direct 1->1000 Edge Exists: {GOAL in ZetaMesh(nodes, final_threshold, geodesic_dists, edge_weights).adjacency[START]}")
    
    print("\n" + "=" * 70)
    print("SECTION 2: THE EXECUTABLE PYTHON SOLUTION")
    print("=" * 70)
    print("See script: zeta_mesh_solver_fast.py (this file)")
    
    print("\n" + "=" * 70)
    print("SECTION 3: SYSTEM TELEMETRY RECEIVED")
    print("=" * 70)
    print(f"Final Status:             {status}")
    print(f"Trajectory Vector:        {trajectory if trajectory else 'N/A'}")
    print(f"Trajectory Length:        {len(trajectory)} nodes ({len(trajectory)-1} hops)")
    print(f"Total Cost (Xylosian):    {total_cost:.6f}")
    print(f"Total Edges Erased:       {total_erased}")
    print(f"Computation Time:         {comp_time:.3f}s")
    print("=" * 70)
    
    return {
        'threshold': final_threshold,
        'edge_count': mesh.edge_count,
        'path_length': path_len,
        'status': status,
        'trajectory': trajectory,
        'total_cost': total_cost,
        'edges_erased': total_erased,
        'comp_time': comp_time
    }

if __name__ == '__main__':
    result = main()
    print('\nResult:', result)