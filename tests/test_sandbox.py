"""Source selection is explicit; missing or duplicate identities never substitute."""
from dataclasses import replace
import unittest

from installer import core, gameplay, inputs, layouts, sandbox, tagrecords
from test_materials import shader_fixture


class SandboxTests(unittest.TestCase):
    def test_runtime_bindings_have_exact_ids_and_source_editions(self):
        scenes = {}
        for group, selection in (('weap', sandbox.WEAPONS), ('vehi', sandbox.VEHICLES)):
            for index, (alias, path) in enumerate(selection):
                record = tagrecords.TagRecord(index, group, path, (), (), 'a' * 64)
                prior = scenes.get(alias, sandbox.SandboxRules(alias, ()))
                scenes[alias] = sandbox.SandboxRules(alias, prior.records + (record,))
        result = sandbox.bind_registry(scenes)
        self.assertEqual([r['runtime_id'] for r in result['weapons']], list(range(10)))
        self.assertEqual([r['runtime_id'] for r in result['vehicles']], list(range(8)))
        self.assertEqual(result['weapons'][8]['alias'], 'pc/timberland.map')
        self.assertEqual(result['vehicles'][7]['alias'], 'pc/a50.map')
        for alias in ('xbox/beavercreek.map', 'pc/timberland.map', 'pc/a50.map'):
            with self.assertRaises(inputs.InputError):
                sandbox.bind_registry({key: value for key, value in scenes.items() if key != alias})
        scene = scenes['pc/a50.map']
        scenes['pc/a50.map'] = replace(scene, records=scene.records * 2)
        with self.assertRaises(inputs.InputError):
            sandbox.bind_registry(scenes)

    def test_generic_reader_preserves_same_shader_metadata(self):
        schemas = layouts.LayoutCatalog()
        record = tagrecords.read_tag(shader_fixture(schemas), 2, schemas)
        self.assertEqual(record.bitmap_datums, (3,))
        self.assertEqual(record.group, 'senv')

    def test_cancel_clears_previous_partial_stage_state(self):
        context = core.StageContext(core.Plan('x', 'p', 'o'))
        context.state['sandbox_rules'] = object()
        token = core.Cancellation()
        token.cancel()
        self.assertEqual(core.bake_sandbox(context, token).status, core.Status.CANCELLED)
        self.assertNotIn('sandbox_rules', context.state)

    def test_powerup_pickup_ids_preserve_existing_and_avoid_flag_ball_sprites(self):
        self.assertEqual(gameplay.OVERSHIELD_ID, 12)
        self.assertEqual(gameplay.CAMO_ID, 16)
        self.assertEqual(gameplay.HEALTH_ID, 17)
        self.assertNotIn(gameplay.CAMO_ID, (13, 14, 15))
        self.assertNotIn(gameplay.HEALTH_ID, (13, 14, 15))


if __name__ == '__main__':
    unittest.main()
