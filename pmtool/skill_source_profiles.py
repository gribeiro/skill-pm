"""Certified model sessions for saved jobs with sources.

Only a reviewed entry in this module can enable a runner. A profile binds
the runner and model to a binary digest and a check of its effective policy.
Certification must exercise the invocation against a local fixture endpoint.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
from typing import Callable, Optional

from pmtool import agent_guard, skills
from pmtool.skill_sources import PROFILE_UNAVAILABLE


@dataclass(frozen=True)
class Profile:
    runner: str
    provider: str
    model: str
    binary_digest: str
    policy_matches: Callable[[str], bool]
    invocation: Callable[[str, dict, Path, Optional[float]], list]


APPROVED = ()


def candidates(choice):
    if choice is None:
        return ()
    runner = choice["runner"]
    # The public model list omits the provider and supports one per runner.
    provider = choice.get("provider", {"claude": "anthropic", "codex": "openai"}.get(runner))
    return tuple(profile for profile in APPROVED
                 if (profile.runner, profile.provider, profile.model) ==
                 (runner, provider, choice["model_id"]))


def require(choice, executable):
    matches = candidates(choice)
    if executable and matches:
        try:
            with Path(executable).open("rb") as binary:
                digest = hashlib.sha256()
                for chunk in iter(lambda: binary.read(65536), b""):
                    digest.update(chunk)
            for profile in matches:
                if digest.hexdigest() == profile.binary_digest and profile.policy_matches(executable):
                    return profile
        except (OSError, ValueError):
            pass
    raise skills.Conflict(PROFILE_UNAVAILABLE)


def resolve(choice, runner_name, runner_var):
    # The empty list must refuse before even resolving a program on PATH.
    if not candidates(choice):
        raise skills.Conflict(PROFILE_UNAVAILABLE)
    try:
        executable = agent_guard.which(runner_name, runner_var)
    except agent_guard.Refused:
        raise skills.Conflict(PROFILE_UNAVAILABLE) from None
    return executable, require(choice, executable)


def environment(folder):
    """Start with an empty runner environment and a private, empty home."""
    return {"HOME": os.fspath(folder), "TMPDIR": os.fspath(folder),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TZ": "UTC",
            "LC_ALL": "C.UTF-8", "PM_SOURCE_RUN": "1"}
