"""Source-test prerequisites; never imported by the packaged runtime."""
import os


def symlink_or_skip(testcase, link, target, *, target_is_directory=False):
    """Skip only the documented Windows missing-symlink-privilege condition."""
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
            testcase.skipTest("Windows account lacks symlink privilege (WinError 1314); symlink security coverage not exercised")
        raise
