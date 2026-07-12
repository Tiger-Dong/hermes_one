import unittest

from voice_controller import ServoVoiceController


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.ctrl = ServoVoiceController(test_mode=True, no_feedback=True)

    def tearDown(self):
        self.ctrl.cleanup()

    def test_rotate_clockwise_default(self):
        cmd = self.ctrl._parse_command("step 1 rotate 20 degrees")
        self.assertEqual(cmd, ("U,0,20,5", "Step 1 rotate clockwise 20 degrees", 0, "stepper", 5))

    def test_rotate_counterclockwise(self):
        cmd = self.ctrl._parse_command("step two rotate counterclockwise 15 degrees")
        self.assertEqual(cmd, ("V,1,15,5", "Step 2 rotate counterclockwise 15 degrees", 1, "stepper", 5))

    def test_rotate_slowly(self):
        cmd = self.ctrl._parse_command("step 2 rotate 50 degrees slowly")
        self.assertEqual(cmd, ("U,1,50,2", "Step 2 rotate clockwise 50 degrees", 1, "stepper", 2))

    def test_move_forward_continuous(self):
        cmd = self.ctrl._parse_command("step three move forward")
        self.assertEqual(cmd, ("X,2,1,5", "Step 3 move forward continuously", 2, "stepper", 5))

    def test_move_forward_quickly(self):
        cmd = self.ctrl._parse_command("step 2 move forward quickly")
        self.assertEqual(cmd, ("X,1,1,9", "Step 2 move forward continuously", 1, "stepper", 9))

    def test_move_forward_steps(self):
        cmd = self.ctrl._parse_command("step four move forward 1000 steps")
        self.assertEqual(cmd, ("Y,3,1000,5", "Step 4 move forward 1000 steps", 3, "stepper", 5))

    def test_move_backward_steps(self):
        cmd = self.ctrl._parse_command("step 2 move backward 100 steps")
        self.assertEqual(cmd, ("Y,1,-100,5", "Step 2 move backward 100 steps", 1, "stepper", 5))

    def test_stop(self):
        cmd = self.ctrl._parse_command("step 2 stop")
        self.assertEqual(cmd, ("Z,1,0", "Step 2 stopped", 1, "stepper", None))


class ProcessInputTests(unittest.TestCase):
    def test_process_and_state(self):
        ctrl = ServoVoiceController(test_mode=True, no_feedback=True, status_json=True)

        ctrl._process_input("step 1 move forward 100 steps slowly")
        self.assertEqual(ctrl.stepper_speeds[0], 2)

        ctrl._process_input("step 1 move backward")
        self.assertTrue(ctrl.stepper_running[0])

        ctrl._process_input("step 1 stop")
        self.assertFalse(ctrl.stepper_running[0])

        ctrl.cleanup()


if __name__ == "__main__":
    unittest.main()
