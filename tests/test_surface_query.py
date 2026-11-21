"""Exact geometric crossings retain source identity without engine-hit assumptions."""
from dataclasses import replace
from fractions import Fraction
import unittest

from installer import collision, inputs, surface_query
import test_collision


class SurfaceQueryTests(unittest.TestCase):
    def tree(self):
        return replace(test_collision.CollisionTests.polygon_tree(), planes=((0., 0., 1., 0.),),
                       surfaces=((0, 0, 5, -1, 3), (collision.FLAG, 0, 6, -1, 4)))

    def test_crossings_preserve_identity_and_both_directions(self):
        tree = self.tree()
        hits = surface_query.segment_crossings(tree, (.25, .25, 1), (.25, .25, -1))
        self.assertEqual([h.surface_index for h in hits], [0, 1])
        self.assertEqual([h.plane_word for h in hits], [0, collision.FLAG])
        self.assertEqual([h.material for h in hits], [3, 4])
        self.assertEqual([h.flags for h in hits], [5, 6])
        self.assertEqual(hits[0].fraction, Fraction(1, 2))
        self.assertEqual(hits[0].position, (Fraction(1, 4), Fraction(1, 4), 0))
        self.assertEqual(hits, surface_query.segment_crossings(tree, (.25, .25, -1), (.25, .25, 1)))

    def test_edge_endpoint_outside_and_coplanar(self):
        tree = self.tree()
        hits = surface_query.segment_crossings(tree, (.5, .5, 0), (.5, .5, 1))
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0].fraction, 0)
        self.assertEqual(surface_query.segment_crossings(tree, (.75, .75, 1), (.75, .75, -1)), ())
        self.assertEqual(surface_query.segment_crossings(tree, (.1, .1, 0), (.2, .2, 0)), ())

    def test_oblique_rational_hit(self):
        tree = replace(self.tree(), planes=((1., 1., 1., 1.),),
                       vertices=((1., 0., 0., 0), (0., 1., 0., 0), (0., 0., 1., 0)))
        hits = surface_query.segment_crossings(tree, (0, 0, 0), (1, 1, 1))
        self.assertEqual(hits[0].fraction, Fraction(1, 3))
        self.assertEqual(hits[0].position, (Fraction(1, 3),) * 3)

    def test_concave_polygon_is_not_replaced_with_convex_hull(self):
        vertices = ((0, 0, 0, 0), (2, 0, 0, 0), (2, 1, 0, 0),
                    (1, 1, 0, 0), (1, 2, 0, 0), (0, 2, 0, 0))
        edges = tuple((i, (i + 1) % 6, (i + 1) % 6, (i - 1) % 6, 0, collision.NULL) for i in range(6))
        tree = replace(self.tree(), vertices=vertices, edges=edges, surfaces=((0, 0, 0, -1, 0),))
        self.assertEqual(len(surface_query.segment_crossings(tree, (.5, 1.5, 1), (.5, 1.5, -1))), 1)
        self.assertEqual(surface_query.segment_crossings(tree, (1.5, 1.5, 1), (1.5, 1.5, -1)), ())

    def test_invalid_coordinates_planes_and_cancellation(self):
        for start in ((True, 0, 0), (float('nan'), 0, 0), (0, 0), (1 << 1025, 0, 0)):
            with self.assertRaises(inputs.InputError):surface_query.segment_crossings(self.tree(), start, (0, 0, 0))
        for tree in (replace(self.tree(), planes=((0, 0, 0, 0),)),
                     replace(self.tree(), surfaces=((7, 0, 0, -1, 0),))):
            with self.assertRaises(inputs.InputError):surface_query.segment_crossings(tree, (0, 0, 1), (0, 0, -1))
        with self.assertRaises(inputs.InputCancelled):
            surface_query.segment_crossings(self.tree(), (0, 0, 1), (0, 0, -1), lambda: True)


if __name__ == '__main__':unittest.main()
