# Credits and licences

| What | From | Licence |
|---|---|---|
| Characters, motion capture (`frontend/public/stage/cast`, `anims.*`) | [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox), recoloured, robe added | MIT |
| Courtroom, textures, exhibits, weather, room sound | Made for this game (`tools/stage`, `frontend/src/stage`) | Same as this repo |
| Speaking model | [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) by Kyutai, ONNX export from [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), run in ONNX Runtime | Weights CC BY 4.0 (`app/voice/cast/voice_space.npy` is part of them), export Apache 2.0 |
| Pronunciations (`app/voice/said.txt.gz`) | [CMU Pronouncing Dictionary](https://github.com/cmusphinx/cmudict), reduced to mouth shapes | BSD 2-clause, notice in `app/voice/said.LICENSE.txt` |
| Lip timing (`frontend/src/voice/lips.json`) | Trained on lines spoken by the game's own voices, with `tools/voice/train_lips.py` | Follows the voices: **CC BY-NC 4.0** |
| Listening model | [SenseVoice Small](https://github.com/FunAudioLLM/SenseVoice), through ONNX Runtime | FunASR model licence |
| Character voices (`app/voice/cast/*.npz`) | Encoded excerpts of the [EARS dataset](https://github.com/facebookresearch/ears_dataset) (Richter et al., Interspeech 2024) | **CC BY-NC 4.0** |
| Tone classifier (`app/voice/tone.npz`) | Trained on [CREMA-D](https://github.com/CheyneyComputerScience/CREMA-D) and EARS | ODbL, **CC BY-NC 4.0** |

**Before charging money for the game:** the three CC BY-NC rows allow non-commercial use
only. Record your own takes and rebuild the cast with `tools/voice/build_cast.py`
(or set `VOICE_ENGINE=azure`), and retrain the tone classifier on CREMA-D alone
with `tools/voice/train_tone.py`. Then run `tools/voice/train_lips.py` on lines spoken
by the new voices.

EARS actors agreed to their recordings being published for speech research. Do not
use these voices to pass as a real person.
