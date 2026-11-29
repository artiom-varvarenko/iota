# Hub timings, tuned 4B and 0.8B on the laptop GPU, 29 Nov 2026

What the running hub reports in `state.timing`, in milliseconds. Raw values: [`hub_timing_4b-q6k-lora-vulkan_2026-11-29.json`](hub_timing_4b-q6k-lora-vulkan_2026-11-29.json).
Setup: Framework 16 laptop, Radeon RX 7700S (8 GB), llama.cpp Vulkan build b12842; sentences tuned Qwen3.5-4B (Q6_K base + LoRA) on 127.0.0.1:8083; buttons tuned Qwen3.5-0.8B (Q8_0 base + LoRA) on 127.0.0.1:8082;
recogniser whisper.cpp whisper-server v1.9.6, Whisper small.en, GPU, 127.0.0.1:8085, silence wait 0.5 s; voice Gradium Phonon (phonon-31m-en); the play command was `true`, so nothing was heard; glasses Even Realities G1, Glassly firmware G1CFW/56, driver g1cfw, both arms connected, in the open case (panel off: each scene is acknowledged and kept in the frame).

## The scripted conversation, 10 runs

`uv run python tools/demo_drive.py --port 8771 --timing 10 --json <file>`: ALL CHECKS PASSED.

| Key | Values | Median | Slowest | Target |
|---|---|---|---|---|
| suggest_ms (last key to three suggestions, includes the 80 ms typing pause) | 30 | 609 | 1071 | about 500 |
| alternatives_ms (tap on a word to its alternatives) | 10 | 668 | 772 |  |
| buttons_ms (heard line to answer buttons) | 20 | 168.5 | 201 |  |
| speak_ms (choice to playback start, audio prepared; play command `true`) | 11 | 1 | 2 | under 200 |
| glasses_ms (scene handed over until both arms acknowledged) | 71 | 527 | 941 | 150 move, 300 new screen |

The slowest suggest_ms is the first run (the other runs' step times: 589 to 625 ms). glasses_ms includes
queueing: demo_drive sends steps back to back, so a scene often waits for the previous one's acknowledgement.
speak_ms is counted only when its value changes (11 of 30 choices) and has no player start-up in it.

## Listening, fed from a file at real-time speed

`uv run python tools/demo_drive.py --port 8771 --watch 150 --json <file>` while the hub's `[stt] capture`
played three synthetic questions in a loop (`ffmpeg -re -i <file> -f s16le -ac 1 -ar 16000 -`).

| Key | Values | Median | Slowest | Target |
|---|---|---|---|---|
| heard_ms (end of speech to answer buttons in the state) | 16 | 830 | 892 | about 1000 |
| buttons_ms (transcript to answer buttons) | 16 | 324 | 392 |  |
| glasses_ms | 23 | 323 | 1421 |  |

The recogniser finished inside the 0.5 s silence wait every time (early recognition), so heard_ms is the
wait plus the answer-buttons request. A synthetic voice without a room or a real microphone; a human
speaker through the laptop microphone is not measured here.
