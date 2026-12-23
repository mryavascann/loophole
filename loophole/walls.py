"""Two walls of the Linux kernel, for the process that a pack runs in. Once up, that process cannot take them down.

Both need no root and no extra package. `files` is Landlock, `system_calls` is a seccomp filter.
"""

import ctypes
import os
import struct

LIBC = ctypes.CDLL(None, use_errno=True)
NO_NEW_PRIVILEGES, SECCOMP, DIE_WITH_PARENT = 38, 22, 1  # prctl options
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446  # Landlock's system calls, the same numbers on every machine
READ = 1 << 2 | 1 << 3  # read files, list folders
RIGHTS = {1: 13, 2: 14, 3: 15}  # how many kinds of access each version of Landlock knows. Later ones add nothing to what is in a file

EPERM, ENOTTY, ENOSYS, SIGKILL = 1, 25, 38, 9
X86_64 = 0xC000003E

# What Python needs to compute and to read its own files, by number on x86_64. Everything else is refused.
ALLOWED = {
    "read": 0, "write": 1, "close": 3, "stat": 4, "fstat": 5, "lstat": 6, "lseek": 8, "mmap": 9, "mprotect": 10,
    "munmap": 11, "brk": 12, "rt_sigaction": 13, "rt_sigprocmask": 14, "rt_sigreturn": 15, "pread64": 17, "readv": 19,
    "writev": 20, "access": 21, "sched_yield": 24, "mremap": 25, "madvise": 28, "dup": 32, "nanosleep": 35, "getpid": 39,
    "exit": 60, "uname": 63, "getcwd": 79, "readlink": 89, "gettimeofday": 96, "getrlimit": 97,
    "getrusage": 98, "sysinfo": 99, "getuid": 102, "getgid": 104, "geteuid": 107, "getegid": 108, "sigaltstack": 131,
    "gettid": 186, "time": 201, "futex": 202, "sched_getaffinity": 204, "getdents64": 217, "clock_gettime": 228,
    "clock_getres": 229, "clock_nanosleep": 230, "exit_group": 231, "newfstatat": 262, "readlinkat": 267,
    "faccessat": 269, "set_robust_list": 273, "getrandom": 318, "statx": 332, "rseq": 334, "faccessat2": 439,
}
OPEN, OPENAT = 2, 257  # allowed to read
CLONE, THREAD = 56, 0x10000  # allowed for a thread, which lives behind the same walls. A new process is not
INSTEAD = {16: ENOTTY, 435: ENOSYS}  # ioctl: this is no terminal. clone3: too old a kernel, so that clone is used
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND | getattr(os, "O_TMPFILE", 0) & ~os.O_DIRECTORY

# The filter is a small program for the kernel: load a word, compare, jump, return.
LOAD, EQUAL, ABOVE, ANY_BIT, RETURN = 0x20, 0x15, 0x35, 0x45, 0x06
NUMBER, MACHINE = 0, 4  # where the kernel puts them in what the filter sees. Arguments follow from 16 on, 8 bytes each
KILL, ERROR, ALLOW = 0x80000000, 0x00050000, 0x7FFF0000


def prctl(option, *values):
    if LIBC.prctl(option, *[ctypes.c_ulong(value) for value in (*values, 0, 0, 0, 0)[:4]]):
        raise OSError(ctypes.get_errno(), f"prctl {option}")


def program():
    """The filter as a list of (code, value, jump if true, jump if false)."""
    steps = [(LOAD, MACHINE, 0, 0), (EQUAL, X86_64, 1, 0), (RETURN, KILL, 0, 0), (LOAD, NUMBER, 0, 0),
             (ABOVE, 0x40000000, 0, 1), (RETURN, KILL, 0, 0)]  # the second set of numbers, for the x32 programs
    for number in sorted(ALLOWED.values()):
        steps += [(EQUAL, number, 0, 1), (RETURN, ALLOW, 0, 0)]
    for number, argument in ((OPEN, 1), (OPENAT, 2)):
        steps += [(EQUAL, number, 0, 4), (LOAD, 16 + 8 * argument, 0, 0), (ANY_BIT, WRITES, 0, 1),
                  (RETURN, ERROR | EPERM, 0, 0), (RETURN, ALLOW, 0, 0)]
    steps += [(EQUAL, CLONE, 0, 4), (LOAD, 16, 0, 0), (ANY_BIT, THREAD, 0, 1), (RETURN, ALLOW, 0, 0),
              (RETURN, ERROR | EPERM, 0, 0)]
    for number, error in INSTEAD.items():
        steps += [(EQUAL, number, 0, 1), (RETURN, ERROR | error, 0, 0)]
    return [*steps, (RETURN, ERROR | EPERM, 0, 0)]


def system_calls():
    """From now on this process can compute, read, and write to what is open already."""
    prctl(DIE_WITH_PARENT, SIGKILL)
    prctl(NO_NEW_PRIVILEGES, 1)
    steps = program()
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", code, yes, no, value) for code, value, yes, no in steps))
    whole = ctypes.create_string_buffer(struct.pack("HxxxxxxP", len(steps), ctypes.addressof(code)))
    prctl(SECCOMP, 2, ctypes.addressof(whole))


def files(readable):
    """From now on this process can read these files and folders, and nothing else. False if the kernel cannot do it."""
    LIBC.syscall.restype = ctypes.c_long
    version = LIBC.syscall(CREATE_RULESET, None, ctypes.c_size_t(0), 1)
    if version < 1:
        return False
    handled = (1 << RIGHTS[min(version, 3)]) - 1
    attributes = ctypes.create_string_buffer(struct.pack("Q", handled), 8)
    rules = LIBC.syscall(CREATE_RULESET, attributes, ctypes.c_size_t(8), 0)
    if rules < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    for path in readable:
        if path.exists():
            place = os.open(path, os.O_PATH | os.O_CLOEXEC)
            rule = ctypes.create_string_buffer(struct.pack("=Qi", READ if path.is_dir() else 1 << 2, place), 12)
            if LIBC.syscall(ADD_RULE, rules, 1, rule, 0):
                raise OSError(ctypes.get_errno(), f"landlock_add_rule {path}")
            os.close(place)
    prctl(NO_NEW_PRIVILEGES, 1)
    if LIBC.syscall(RESTRICT_SELF, rules, 0):
        raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    os.close(rules)
    return True
