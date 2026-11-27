# Conservative navigation-volume query

This helper uses source BSP3D partition planes to keep an upright capsule within known source BSP space. FREE represents any valid flagged source leaf. The navigation policy treats source NULL as SOLID. The helper provides conservative plane contacts. Exact surface intersection requires traversing BSP2D references, including thin, internal and two-sided surfaces.

## Packet and API

The big-endian NCB1 header contains eight 32-bit words for magic, version, node count, plane count, node offset, plane offset, total bytes and Q16 margin. Each 12-byte node stores a plane index and back and front children. Each 16-byte plane stores a signed Q30 normal and Q16 distance. The terminal words are 0x80000000 for FREE and 0xffffffff for SOLID. Version 1 ends with the original node and plane regions. Version 2 puts the plane region after the nodes and appends one material byte per plane. Material IDs run from 0 to 32, with 255 for an unknown binding. Open validates regions, counts, references, coordinate limits and near-unit normals. The opened packet must remain immutable and alive.

`nav_collision_sweep` accepts source XYZ capsule centers, Q16 radius and halfsegment. Z is vertical. It returns a conservative earliest blocked fraction in Q16 for movement rollback. `initial_overlap` means the conservative interval includes zero. Rounding can also flag an extremely close future contact. Invalid/LIMIT leave output unchanged and must be treated as blocked by callers. A zero-length sweep tests conservative occupancy.

A blocked sweep also tracks which partition plane last advanced the interval entry. `nav_collision_material` resolves that plane to a clear-facing Q30 normal and an optional material on version 2 packets. An initial overlap can lack a limiting plane. A version 2 packet can mark the material unknown when the surfaces sharing a plane have different materials or the plane has no surface binding.

For each source plane the capsule support is `radius*ONE + halfsegment*abs(normal.z) + margin*ONE`. Both expanded front/back intervals are traversed. A solid partition cell is expanded by its halfspaces, which contains the capsule Minkowski sum but can overestimate it around corners. Global segment entry fractions round down and exits round up, so discrete interval clipping cannot remove a true expanded-cell contact. The query may conservatively block free movement; it never claims exact contact normals or full physical collision.

Coordinates/distances are bounded to +/-2048 units, radius to 4 and halfsegment to 8. Normal components are bounded to ONE and squared-length error to2^38. The minimum margin is 4 Q16 units, covering the allowed near-unit support excess and nearest-rounded plane coefficient errors under these bounds. Dot products, support, interval differences and binary fraction remainders stay within signed/unsigned 64-bit limits. The 16-bit fraction loop uses no division helper.

The fixed 64-entry pending stack and visit budget `4*nodes+64` fail closed. No heap, UI, hardware access or renderer state is used. Query timing is unmeasured here; callers must measure input polling gaps when integrating it.

## Evidence

Host GCC UB/signed-overflow trap testing passed 10,038 synthetic cases against exact Python Fraction expanded-cell intervals, including oblique normals, crossing/touch/stationary capsules and extreme supported coordinates. Eight invalid cases preserved output; a cyclic tree exhausted the bound and preserved output. Native SH2 compilation yielded 2188 text bytes, no undefined symbols, open 44-byte and sweep 892-byte static stack reports.

The actual source packet SHA256 971299742c196e3ed098636e4012343bb008557d1449ee6c0bf41b21f121e653 opened successfully. Source-derived radius 13108, halfsegment 9831 and eye-to-center 17695 classify both original viewer starts as clear, at center Z 8801. Both downward sweeps hit the conservative blocked volume; one start has an overhang above, so raising both starts is not safe. These are host source-volume fixtures, not hardware or full-player acceptance. Local receipts accompany the helper.
