import unittest

from voice_controller import ServoVoiceController


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.ctrl = ServoVoiceController(test_mode=True, no_feedback=True)

    def tearDown(self):
        self.ctrl.cleanup()

    def test_rotate_clockwise_default(self):
        cmd = self.ctrl._parse_command("step 1 rotate 20 degrees")
        self.assertEqual(cmd, ("U,0,20,8", "Step 1 rotate clockwise 20 degrees", 0, "stepper", 8))

    def test_rotate_counterclockwise(self):
        cmd = self.ctrl._parse_command("step two rotate counterclockwise 15 degrees")
        self.assertEqual(cmd, ("V,1,15,8", "Step 2 rotate counterclockwise 15 degrees", 1, "stepper", 8))

    def test_speed_level_commands(self):
        cmd = self.ctrl._parse_command("step 1 slow")
        self.assertEqual(cmd, ("C,0,3", "Step 1 set to speed 3", 0, "stepper", None))
        self.assertEqual(self.ctrl._parse_command("step two normal"), ("C,1,8", "Step 2 set to speed 8", 1, "stepper", None))
        self.assertEqual(self.ctrl._parse_command("step three fast"), ("C,2,16", "Step 3 set to speed 16", 2, "stepper", None))
        self.assertEqual(self.ctrl._parse_command("step four slower"), ("C,3,3", "Step 4 set to speed 3", 3, "stepper", None))
        self.assertEqual(self.ctrl._parse_command("step five faster"), ("C,4,16", "Step 5 set to speed 16", 4, "stepper", None))

    def test_rotate_slowly(self):
        cmd = self.ctrl._parse_command("step 2 rotate 50 degrees slowly")
        self.assertEqual(cmd, ("U,1,50,3", "Step 2 rotate clockwise 50 degrees", 1, "stepper", 3))

    def test_move_forward_requires_explicit_continuous_keyword(self):
        cmd = self.ctrl._parse_command("step three move forward")
        self.assertIsNone(cmd)

    def test_move_forward_continuous(self):
        cmd = self.ctrl._parse_command("step 2 move forward continuously quickly")
        self.assertEqual(cmd, ("X,1,1,16", "Step 2 move forward continuously", 1, "stepper", 16))

    def test_move_forward_steps(self):
        cmd = self.ctrl._parse_command("step four move forward 1000 steps")
        self.assertEqual(cmd, ("Y,3,1000,8", "Step 4 move forward 1000 steps", 3, "stepper", 8))

    def test_move_backward_steps(self):
        cmd = self.ctrl._parse_command("step 2 move backward 100 steps")
        self.assertEqual(cmd, ("Y,1,-100,8", "Step 2 move backward 100 steps", 1, "stepper", 8))

    def test_stop(self):
        cmd = self.ctrl._parse_command("step 2 stop")
        self.assertEqual(cmd, ("Z,1,0", "Step 2 stopped", 1, "stepper", None))


class ProcessInputTests(unittest.TestCase):
    def test_process_and_state(self):
        ctrl = ServoVoiceController(test_mode=True, no_feedback=True, status_json=True)

        ctrl._process_input("step 1 move forward 100 steps slowly")
        self.assertEqual(ctrl.stepper_speeds[0], 3)

        ctrl._process_input("step 1 move backward continuously")
        self.assertTrue(ctrl.stepper_running[0])

        ctrl._process_input("step 1 stop")
        self.assertFalse(ctrl.stepper_running[0])

        ctrl.cleanup()


if __name__ == "__main__":
    unittest.main()
