"""The `opendive` command.

    opendive do "मेरे Desktop पर notes नाम का फ़ोल्डर बनाओ"
    opendive do --voice --speak
    opendive doctor
    opendive languages
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from . import __version__, languages
from .config import VENDORS, Config, ConfigError, load

YES = {"y", "yes", "haan", "han", "ha", "हाँ", "हां", "ho", "hoy", "ji", "avunu", "aam", "ama", "hya"}


def _speak(text: str, language: str, cfg: Config, enabled: bool) -> None:
    if not enabled or not text.strip():
        return
    from .voice import tts

    if not tts.can_speak(language):
        return
    try:
        tts.play(tts.synthesize(text, language, cfg.api_key("sarvam"), cfg.base_url("sarvam")))
    except Exception as exc:  # a reply that cannot be spoken is still printed
        print(f"(could not speak the reply: {exc})", file=sys.stderr)


def _hear(args, cfg: Config) -> tuple[str, str]:
    """(task text, language heard) from the microphone or a WAV file."""
    from .voice import audio, mic
    from .voice.stt import make_stt

    if args.voice_file:
        pcm, rate = audio.read_wav(args.voice_file)
        pcm, rate = audio.resample(pcm, rate), audio.RATE
    else:
        pcm, rate = mic.record_until_enter(), audio.RATE
    stt = make_stt(args.stt or cfg.stt_spec(), cfg)
    heard = asyncio.run(stt.transcribe(pcm, rate))
    return heard.text, heard.language


def cmd_do(args) -> int:
    from .hands.agent import DoAgent, Hooks
    from .llm import get_model

    cfg = load(args.config, provider=args.provider, stt=args.stt, language=args.language, max_turns=args.max_turns)
    language = languages.normalize(cfg.language)
    task = " ".join(args.task).strip()
    if args.voice or args.voice_file:
        try:
            task, heard = _hear(args, cfg)
        except Exception as exc:
            print(f"error: could not understand the recording: {exc}", file=sys.stderr)
            return 2
        language = heard or language
        print(f"You said: {task}")
    language = language or languages.guess(task)
    if not task:
        print('Nothing to do. Example: opendive do "Desktop par hello.py banao"  (or --voice to speak)')
        return 2

    model = get_model(cfg.model_spec(), cfg)

    def say(text: str) -> None:
        print(f"\n{text}\n", flush=True)
        _speak(text, language, cfg, args.speak)

    def confirm(question: str) -> bool:
        print(f"\n? {question}", flush=True)
        _speak(question.splitlines()[0], language, cfg, args.speak)
        try:
            return input("  [y/N] ").strip().lower() in YES
        except EOFError:
            return False

    def log(step: str) -> None:
        if not args.quiet:
            print(f"  > {step}", flush=True)

    agent = DoAgent(model, Hooks(confirm=confirm, say=say, log=log), cfg.data_dir, language=language,
                    cwd=args.cwd or os.getcwd(), max_turns=cfg.max_turns)
    print(f"Model: {model.name}" + (f"  |  Language: {languages.name(language)}" if language else ""), flush=True)
    try:
        outcome = asyncio.run(agent.run(task))
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    if not outcome.done:
        print(outcome.summary)
        return 1
    return 0


def cmd_doctor(args) -> int:
    from .hands import apps, browser

    cfg = load(args.config)
    print(f"Opendive {__version__}, Python {sys.version.split()[0]}, {sys.platform}\n")
    print("Keys found (names only):")
    found = False
    for name, vendor in VENDORS.items():
        env = cfg.key_env(name) if vendor.key_envs else None
        if env:
            found = True
            print(f"  {name:<10} {env}")
    if not found:
        print("  none. Set at least one, e.g. GEMINI_API_KEY, or use a local model: --provider ollama:qwen3")
    for label, pick in (("Model", cfg.model_spec), ("Speech-to-text", cfg.stt_spec)):
        try:
            print(f"\n{label}: {pick()}")
        except ConfigError as exc:
            print(f"\n{label}: not set. {exc}")
    print("\nBrowser (agent-browser): " + ("found" if browser.available() else f"not installed. {browser.INSTALL_HINT}"))
    have = apps.installed()
    print("App CLIs found: " + (", ".join(sorted(have)) if have else "none"))
    try:
        import sounddevice  # noqa: F401

        print('Microphone support: yes')
    except ImportError:
        print('Microphone support: no (pip install -e ".[voice]")')
    return 0


def cmd_languages(args) -> int:
    from .voice.tts import VOICES

    print("Indian languages (speech-to-text with Sarvam; * = spoken replies too):")
    for code, name in languages.INDIAN.items():
        print(f"  {code:<4} {name}{' *' if code in VOICES else ''}")
    print("\nAlso: " + ", ".join(f"{n} ({c})" for c, n in languages.OTHER.items()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="opendive", description="Speak to your computer in your language; it does the task.")
    p.add_argument("--version", action="version", version=f"opendive {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("do", help="do a task (type it, or speak it with --voice)")
    d.add_argument("task", nargs="*", help='what to do, e.g. "Downloads ke PDF ek folder mein daal do"')
    d.add_argument("--provider", help="vendor:model, e.g. gemini:gemini-3.5-flash, sarvam:sarvam-105b, ollama:qwen3")
    d.add_argument("--voice", action="store_true", help="speak the task into the microphone")
    d.add_argument("--voice-file", help="read the spoken task from a 16-bit WAV file")
    d.add_argument("--stt", help="speech-to-text, e.g. sarvam:saaras:v4 (default when SARVAM_API_KEY is set)")
    d.add_argument("--language", help="your language code (hi, ta, bn, ...) or auto (default)")
    d.add_argument("--speak", action="store_true", help="say replies aloud (Sarvam: 11 Indian languages and English)")
    d.add_argument("--cwd", help="folder commands run in (default: the current folder)")
    d.add_argument("--max-turns", type=int, help="most steps before giving up (default 15)")
    d.add_argument("--quiet", action="store_true", help="hide each step")
    d.add_argument("--config", help="config file (default ~/.config/opendive/config.toml)")
    d.set_defaults(func=cmd_do)

    doc = sub.add_parser("doctor", help="show which keys, model, browser and apps Opendive can use")
    doc.add_argument("--config")
    doc.set_defaults(func=cmd_doctor)

    lang = sub.add_parser("languages", help="list the languages Opendive understands and speaks")
    lang.set_defaults(func=cmd_languages)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ConfigError, languages.LanguageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
