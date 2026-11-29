"""Source-free regression for the installer and its packet/standing-guard binding."""
import struct
import unittest
import zlib

from installer import collision, game_collision_certs, game_maps_packets, inputs

FREE = 0x80000000
SOLID = 0xffffffff


def _fixture():
    tree = collision.CollisionTree(((0, 1, FREE), (1, SOLID, FREE)),
                                   ((1., 0., 0., 0.), (0., 1., 0., 0.)),
                                   ((),), (), (), (), (), ())
    biped = {'radius_q16':65536, 'halfsegment_q16':0, 'eye_to_center_q16':0, 'standing camera height':0.0}
    starts = [dict(position=(x,y,0.), facing=0., bsp=0, team=0, game_types=(2,0,0,0))
              for x,y in ((.8,.8),(.6,.6),(0.,0.),(2.,2.))]
    nav, nodes, planes = game_maps_packets.navigation_packet(tree,lambda:False,leaf_clusters=(0,))
    return tree,nav,nodes,planes,starts,biped


class TestSourceCertificates(unittest.TestCase):
    def test_repeated_build_and_standing_guard_use_wire_coefficients(self):
        args = _fixture()
        tree,nav,nodes,planes,starts,biped = args
        packet, axes, receipt = game_collision_certs.build(*args,lambda:False)
        self.assertEqual(packet,game_collision_certs.build(*args,lambda:False)[0])
        self.assertTrue(packet.startswith(nav+b'CER3'))
        count,base_crc,table_crc,shift = struct.unpack_from('>4I',packet,len(nav)+4)
        self.assertEqual((count,base_crc,table_crc),(1,zlib.crc32(nav),zlib.crc32(packet[len(nav)+16:])))
        self.assertEqual(receipt['records'],count)
        offsets = struct.unpack_from('>3H',packet,len(nav)+20)
        self.assertEqual(offsets,(0,0,1))
        x,y,z,norm,bound = struct.unpack_from('>3iIi',packet,len(nav)+28)
        self.assertEqual(axes[2][0],game_collision_certs.Axis((x,y,z),norm,bound*(1<<shift)))
        self.assertEqual(game_maps_packets.spawn_packet(starts,biped,nodes,planes,lambda:False)[1],[3])
        self.assertEqual(game_maps_packets.spawn_packet(starts,biped,nodes,planes,lambda:False,axes)[1],[0,3])

    def test_off_axis_three_plane_corner_and_true_overlap(self):
        # The first sphere misses the negative octant by less than 0.001 units.
        # Moving it 0.002 units toward the origin gives a genuine intersection.
        tree = collision.CollisionTree(((0,1,FREE),(1,2,FREE),(2,SOLID,FREE)),
                                      ((1.,0.,0.,0.),(0.,1.,0.,0.),(0.,0.,1.,0.)),
                                      ((),), (), (), (), (), ())
        point = (38332,24827,47045)
        inside = tuple(v-100 for v in point)
        biped = dict(radius_q16=65536, halfsegment_q16=0, eye_to_center_q16=0)
        biped['standing camera height'] = 0.
        starts = [dict(position=tuple(v/65536 for v in q), facing=0., bsp=0, team=0,
                       game_types=(2,0,0,0)) for q in (point,inside)]
        self.assertGreater(sum(v*v for v in point),65540**2)
        self.assertLess(sum(v*v for v in inside),65540**2)
        nav,nodes,planes = game_maps_packets.navigation_packet(tree,lambda:False,leaf_clusters=(0,))
        packet,axes,receipt = game_collision_certs.build(tree,nav,nodes,planes,starts,biped,lambda:False)
        self.assertEqual(receipt['records'],1)
        self.assertTrue(packet.startswith(nav))
        self.assertEqual(game_maps_packets.spawn_packet(starts,biped,nodes,planes,lambda:False,axes)[1],[0])

    def test_opposite_offset_errors_bound_each_complete_cell(self):
        # Both solid quadrants imply x+y <= 0. Their coordinate planes have
        # opposite offset errors when rounded to Q16. The upper bound of the
        # complete sum should keep that cancellation.
        q = game_collision_certs.ONE
        packed = ((q,0,0,0),(0,q,0,0))
        originals = ((1.,0.,0.,.375/65536),(0.,1.,0.,-.375/65536))
        rows = [game_collision_certs.Constraint(i,1,0,packed[i][:3]) for i in range(2)]
        combined = game_collision_certs._combined_axis(rows,(1,1),packed,originals)
        self.assertEqual(combined.normal,(q,q,0))
        self.assertEqual(combined.limit,0)
        self.assertGreaterEqual(combined.norm**2,2*q*q)
        self.assertFalse(combined.separates((0,0,0),1,0))

    def test_incline_separator_covers_both_ends_of_a_low_overhang(self):
        # This solid corner occupies x <= 0, z >= 0. A sphere can travel up
        # a 1:2 slope alongside it while its axis-aligned supports overlap.
        cert = game_collision_certs
        q = cert.ONE
        original = ((1., 0., 0., 0.), (0., 0., -1., 0.))
        rows = (cert.Constraint(0, 1, 0, (q, 0, 0)),
                cert.Constraint(1, 1, 0, (0, 0, -q)))
        step = (4096, 0, 2048)
        selected, weights = next(cert._incline_weights(rows, step))
        axis = cert._source_axis(selected, weights, original)
        # The corner distance is > 0.2 at both endpoints. Each individual
        # source plane alone fails the padded radius test at the first point.
        radius = 13112
        start = (7864, 0, -11797)
        end = tuple(x + dx for x, dx in zip(start, step))
        self.assertLess(max(start[0], -start[2]), radius)
        self.assertTrue(axis.separates(start, radius, 0))
        self.assertTrue(axis.separates(end, radius, 0))
        self.assertFalse(axis.separates((256, 0, -256), radius, 0))
        self.assertEqual(list(cert._incline_weights(rows, (0, 1, 0))), [])

    def test_nominal_enclosure_and_source_plane_quantization(self):
        # The rounded x=0 plane touches the outer margin of the first sphere.
        # The author placed the plane 0.375 Q16 units farther away. The second
        # sphere penetrates that authored margin by 0.625 Q16 units.
        tree = collision.CollisionTree(((0,SOLID,FREE),), ((1.,0.,0.,-.375/65536),),
                                      ((),), (), (), (), (), ())
        biped = dict(radius_q16=65536, halfsegment_q16=0, eye_to_center_q16=0)
        biped['standing camera height'] = 0.
        starts = [dict(position=(v/65536,0.,0.), facing=0., bsp=0, team=0,
                       game_types=(2,0,0,0)) for v in (65540,65539)]
        nav,nodes,planes = game_maps_packets.navigation_packet(tree,lambda:False,leaf_clusters=(0,))
        self.assertTrue(game_collision_certs._source_enclosure(planes,tree.planes,4,lambda:False)[0])
        self.assertFalse(game_collision_certs._source_enclosure(planes,((1.,0.,0.,-5/65536),),4,lambda:False)[0])
        _,axes,receipt = game_collision_certs.build(tree,nav,nodes,planes,starts,biped,lambda:False)
        self.assertEqual(receipt['records'],1)
        self.assertEqual(game_maps_packets.spawn_packet(starts,biped,nodes,planes,lambda:False,axes)[1],[0])

    def test_signed_wire_offset_boundaries(self):
        unit = 1 << 16
        limits = game_collision_certs._offset_shift
        self.assertEqual(limits(-(1<<31)*unit, ((1<<31)-1)*unit),16)
        self.assertEqual(limits(-(1<<31)*unit-unit+1,0),16)
        self.assertEqual(limits(-(1<<31)*unit-unit,0),17)
        self.assertEqual(limits(0,((1<<31)-1)*unit+1),17)

    def test_cancel_and_mismatched_source_binding(self):
        args = _fixture()
        with self.assertRaises(inputs.InputCancelled):
            game_collision_certs.build(*args,lambda:True)
        tree,nav,nodes,planes,starts,biped=args
        corrupt=bytearray(nav)
        corrupt[67]=1
        with self.assertRaises(inputs.InputError):
            game_collision_certs.build(tree,corrupt,nodes,planes,starts,biped,lambda:False)

if __name__ == '__main__':
    unittest.main()
