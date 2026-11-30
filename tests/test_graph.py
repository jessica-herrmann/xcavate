"""Tests for xcavate.core.graph."""

import numpy as np
import pytest

from xcavate.core.graph import _resolve_nonconsecutive, build_graph
from xcavate.core.preprocessing import interpolate_network, get_vessel_boundaries


def _prepare_graph_inputs(simple_network_points, coord_num_dict, nozzle_radius=0.125):
    """Helper to run interpolation and prepare inputs for build_graph."""
    num_columns = 3
    points_interp = interpolate_network(
        simple_network_points, coord_num_dict, nozzle_radius, num_columns
    )

    boundaries = get_vessel_boundaries(points_interp, coord_num_dict)
    coord_num_dict_interp = {v: info["count"] for v, info in boundaries.items()}
    vessel_start_nodes = [info["start"] for v, info in boundaries.items()]

    # Use only xyz columns for the graph
    points_xyz = points_interp[:, :3]

    # For the Y-shaped network, node 0 is the inlet (bottom of trunk)
    # and the last nodes of vessels 1 and 2 are outlets (tips of daughters).
    inlet_nodes = [boundaries[0]["start"]]
    outlet_nodes = [boundaries[1]["end"], boundaries[2]["end"]]

    return points_xyz, coord_num_dict_interp, vessel_start_nodes, inlet_nodes, outlet_nodes


class TestBuildGraph:
    """Tests for the build_graph function."""

    def test_build_graph_returns_all_components(
        self, simple_network_points, coord_num_dict
    ):
        """build_graph should return a 7-tuple with expected types."""
        args = _prepare_graph_inputs(simple_network_points, coord_num_dict)
        result = build_graph(*args)

        assert isinstance(result, tuple)
        assert len(result) == 7

        graph, branch_dict, branchpoint_list, bp_daughter_dict, endpoint_nodes, nodes_by_vessel, repeat_daughters = result

        assert isinstance(graph, dict)
        assert isinstance(branch_dict, dict)
        assert isinstance(branchpoint_list, list)
        assert isinstance(bp_daughter_dict, dict)
        assert isinstance(endpoint_nodes, list)
        assert isinstance(nodes_by_vessel, dict)
        assert isinstance(repeat_daughters, set)

    def test_graph_has_self_loops(self, simple_network_points, coord_num_dict):
        """Every node should appear in its own adjacency list."""
        args = _prepare_graph_inputs(simple_network_points, coord_num_dict)
        graph = build_graph(*args)[0]

        for node, neighbors in graph.items():
            assert node in neighbors, f"Node {node} missing self-loop"

    def test_adjacency_mostly_symmetric(self, simple_network_points, coord_num_dict):
        """Most edges should be symmetric (branchpoint wiring may remove some)."""
        args = _prepare_graph_inputs(simple_network_points, coord_num_dict)
        graph = build_graph(*args)[0]

        symmetric = 0
        total = 0
        for node_a, neighbors in graph.items():
            for node_b in neighbors:
                if node_b == node_a:
                    continue
                total += 1
                if node_a in graph.get(node_b, []):
                    symmetric += 1

        # Vast majority of edges should be symmetric; branchpoint resolution
        # may intentionally remove a few back-edges.
        assert symmetric / total > 0.9, (
            f"Too many asymmetric edges: {symmetric}/{total} symmetric"
        )

    def test_branchpoint_detection(self, simple_network_points, coord_num_dict):
        """For the Y-shaped network there should be branchpoints with 2-daughter pairs."""
        args = _prepare_graph_inputs(simple_network_points, coord_num_dict)
        _, branch_dict, branchpoint_list, _, _, _, _ = build_graph(*args)

        # Should have at least one branchpoint
        assert len(branch_dict) >= 1

        # Every parent should have exactly 2 daughters
        for parent, daughters in branch_dict.items():
            assert len(daughters) == 2, (
                f"Branchpoint {parent} has {len(daughters)} daughters, expected 2"
            )


class TestNonConsecutiveDaughters:
    """The v0/v1 rule for an endpoint whose two nearest nodes (in other
    vessels) are not consecutive.  See ``_resolve_nonconsecutive``."""

    @staticmethod
    def _network(mid_vessel1):
        """Three vessels; only node 3 (end of vessel 0) is a branch endpoint.

        Vessel 2's node 9 is the nearest node to the endpoint (0.1 mm).
        ``mid_vessel1`` places vessel 1's node 5, the other close node.
        """
        v0 = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 2.0], [0.0, 0.0, 3.0]]
        v1 = [[0.5, -6.0, 3.0], mid_vessel1, [0.5, 3.0, 3.0], [0.5, 9.0, 3.0]]
        v2 = [[0.1, 5.0, 3.0], [0.1, 0.0, 3.0], [0.1, -4.0, 3.0], [0.1, -9.0, 3.0]]
        points = np.array(v0 + v1 + v2)
        return build_graph(
            points, {0: 4, 1: 4, 2: 4}, vessel_start_nodes=[0, 4, 8],
            inlet_nodes=[0], outlet_nodes=[4, 7, 8, 11],
        )

    def test_lower_numbered_node_becomes_first_daughter(self):
        """Nearest = node 9 (0.1 mm), second nearest = node 5 (0.5 mm).

        v0/v1 take min(9, 5) = 5 as daughter 1, and the neighbour of the
        *nearest* node that is closer to the endpoint (node 10) as
        daughter 2.  (v2.1.0 gave [9, 10].)
        """
        graph, branch_dict, *_ = self._network([0.5, 0.0, 3.0])
        assert list(branch_dict) == [3]
        assert [int(d) for d in branch_dict[3]] == [5, 10]
        assert 5 in graph[3] and 10 in graph[3]
        assert 9 not in graph[3]

    def test_exact_tie_keeps_a_nearest_node_and_its_neighbour(self):
        """Nodes 5 and 9 exactly equidistant from the endpoint: the v0/v1
        result would depend on NumPy's unstable sort, so the legacy rule is
        not applied and the pair is a nearest node plus its neighbour."""
        _, branch_dict, *_ = self._network([-0.1, 0.0, 3.0])
        d1, d2 = (int(d) for d in branch_dict[3])
        assert d1 in (5, 9)
        assert abs(d1 - d2) == 1

    def test_resolve_nonconsecutive_rule(self):
        points = np.array(
            [[0.0, 0.0, 0.0]]                                   # 0: endpoint
            + [[9.0, 9.0, 9.0], [0.5, 0.0, 0.0], [9.0, 9.0, 9.0]]   # 1-3: node 2 is second nearest
            + [[0.1, 5.0, 0.0], [0.1, 0.0, 0.0], [0.1, -4.0, 0.0]]  # 4-6: node 5 is nearest
        )
        # legacy rule: daughter 1 = lower index; daughter 2 = nearer neighbour of the nearest node
        assert _resolve_nonconsecutive(points, 0, 5, 2) == (2, 6)
        # nearest node already has the lower index: both rules agree
        assert _resolve_nonconsecutive(points, 0, 2, 5)[0] == 2
        # no second node given (exact tie at the call site): nearest node is daughter 1
        assert _resolve_nonconsecutive(points, 0, 5) == (5, 6)
