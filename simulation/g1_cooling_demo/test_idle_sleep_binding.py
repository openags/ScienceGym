"""Repeated composition must preserve an already configured contact-wake policy."""
from pathlib import Path
import tempfile
import unittest

import mujoco

import idle_key_sleep
import idle_object_sleep


class SleepComposition(unittest.TestCase):
    def test_repeated_binding_preserves_unselected_robot(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'world.xml'
            bodies=''.join(f'<body name="{name}"><freejoint/><geom size=".01" mass=".1"/></body>'
                for name in [*[f'nicolet_key_{i}' for i in range(4)],*idle_object_sleep.SELECTED,'robot'])
            path.write_text('<mujoco><option><flag sleep="enable"/></option><worldbody>'+bodies+'</worldbody></mujoco>')
            original=mujoco.MjModel.from_xml_path(str(path))
            original_robot_policy=original.tree_sleep_policy[original.body_treeid[original.body('robot').id]]
            for module in [idle_key_sleep,idle_object_sleep]:
                first=module.bind(path);second=module.bind(path)
                self.assertEqual(len(first['changed_trees']),4)
                self.assertEqual(second['changed_trees'],[])
                self.assertTrue(all(second['compiled_preservation'].values()))
            model=mujoco.MjModel.from_xml_path(str(path))
            self.assertEqual(model.tree_sleep_policy[model.body_treeid[model.body('robot').id]],
                             original_robot_policy)


if __name__=='__main__':unittest.main()
