"""Asset-free tests for grounding an authored player start on its finite support."""
import math
import struct
import unittest

from installer import game_maps_packets as packets


class FloorFixture:
    def __init__(self, slope, offset=0.0, barrier=False):
        normal = math.hypot(slope, 1)
        self.planes = [(-slope/normal, 0., 1/normal, offset/normal)]
        self.surfaces = [(0, 0, 0, 0, 0)]
        if barrier:
            self.planes.append((0., 0., -1., .001))
            self.surfaces.append((1, 0, 0, 0, 0))

    def polygon_vertices(self, index, cancelled):
        return enumerate([(-2., -2.), (2., -2.), (2., 2.), (-2., 2.)])


class TestSpawnGrounding(unittest.TestCase):
    def packet(self, tree, x, feet):
        biped = {'standing camera height': .625, 'eye_to_center_q16':16384,
                 'radius_q16':16384, 'halfsegment_q16':8192, 'maximum slope angle':math.pi/4}
        start = {'position':(x,0.,feet), 'bsp':0, 'facing':math.pi/2,
                 'team':1, 'game_types':(1,2,3,4)}
        planes = [tuple(round(v*2**30) for v in plane[:3]) + (round(plane[3]*65536),)
                  for plane in tree.planes]
        grounded = []
        raw, ok, rejected = packets.spawn_packet([start], biped, [(0,0xffffffff,0x80000000)],
                                                 planes, lambda:False, tree=tree, grounded=grounded)
        return raw, ok, rejected, grounded

    def test_incline_preserves_source_fields(self):
        raw, ok, _, grounded = self.packet(FloorFixture(.5), .5, .251)
        self.assertEqual(ok,[0])
        self.assertEqual(len(grounded),1)
        self.assertGreater(grounded[0]['lift_q16'],0)
        row = struct.unpack_from('>3iIhh4HI',raw,16)
        self.assertEqual(row[:2],(32768,0))
        self.assertEqual(row[3:],(1<<30,0,1,1,2,3,4,0))

    def test_below_floor_and_separate_level(self):
        self.assertEqual(self.packet(FloorFixture(0),0.,-.002)[1],[0])
        self.assertEqual(self.packet(FloorFixture(0,barrier=True),0.,-.002)[1],[])
        self.assertEqual(self.packet(FloorFixture(0),0.,-1.)[1],[])

    def test_finite_edge_and_clear_original(self):
        self.assertEqual(self.packet(FloorFixture(.5),1.999,1.001)[1],[])
        _, ok, _, grounded = self.packet(FloorFixture(0),0.,.05)
        self.assertEqual((ok,grounded),([0],[]))


if __name__ == '__main__':
    unittest.main()
