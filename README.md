# voice-controlled-michelson-interferometer

voice-controlled-michelson-interferometer is a Python and Arduino controller for the adjustment motors of a Michelson interferometer. The current version accepts English and Chinese text commands and sends them over serial to up to three Arduino boards controlling six stepper motors.

- [Controller setup and command reference](arduino-servo-voice-control/README.md)
- [Python controller](arduino-servo-voice-control/voice_controller.py)
- [Arduino firmware](arduino-servo-voice-control/servo_controller/servo_controller.ino)

To try the command flow without Arduino hardware, run the following with Python 3.12 or later and `uv` installed.

```sh
cd arduino-servo-voice-control
uv sync
uv run python voice_controller.py --test --no-feedback
```

At the prompt, enter `step 1 rotate clockwise 20 degrees` or `全部归零`.
