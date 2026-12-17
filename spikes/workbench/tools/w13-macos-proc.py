#!/usr/bin/env python3
# W13 macOS 固定采样助手：
# - 仅响应本机父进程（W12 服务）发来的固定 JSON 行协议请求，只采样调用方显式登记的“直接子进程根”及其真实后代；
# - 先用 proc_pidinfo(TBSDINFO) 校验真实 ppid/进程身份，再读取 rusage/taskinfo 必要字段，读取前后复核防 PID 复用竞态；
# - 不枚举全机进程、不读取命令行/路径/环境/私有信息；不猜测时钟换算或页大小；无网络、不落盘。
import sys
import os
import json
import re
import ctypes
import struct
import time

MAX_ROOTS = 32
MAX_PROCESSES = 192
MAX_DEPTH = 24
MAX_ERRORS = 8
CHILD_BUF = 256
MAX_PID = 4194304
PROC_PIDTBSDINFO = 3
PROC_PIDTASKINFO = 4
RUSAGE_INFO_V4 = 4

libproc = ctypes.CDLL('/usr/lib/libproc.dylib')
libproc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
libproc.proc_pid_rusage.restype = ctypes.c_int
libproc.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
libproc.proc_pidinfo.restype = ctypes.c_int
libproc.proc_listchildpids.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
libproc.proc_listchildpids.restype = ctypes.c_int


class MachTimebase(ctypes.Structure):
    _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]


class ProcBsdInfo(ctypes.Structure):
    # 仅用于读取真实 ppid/pid/启动时间以校验归属与身份；不读取/返回 comm/name 等私有信息。
    _fields_ = [
        ('pbi_flags', ctypes.c_uint32), ('pbi_status', ctypes.c_uint32),
        ('pbi_xstatus', ctypes.c_uint32), ('pbi_pid', ctypes.c_uint32),
        ('pbi_ppid', ctypes.c_uint32), ('pbi_uid', ctypes.c_uint32),
        ('pbi_gid', ctypes.c_uint32), ('pbi_ruid', ctypes.c_uint32),
        ('pbi_rgid', ctypes.c_uint32), ('pbi_svuid', ctypes.c_uint32),
        ('pbi_svgid', ctypes.c_uint32), ('rfu_1', ctypes.c_uint32),
        # 保持 BSD info 中进程短名/名称字段的 ABI 占位长度；仅作 padding，不读取也不输出。
        ('_comm_pad', ctypes.c_char * 16), ('_name_pad', ctypes.c_char * 32),
        ('pbi_nfiles', ctypes.c_uint32), ('pbi_pgid', ctypes.c_uint32),
        ('pbi_pjobc', ctypes.c_uint32), ('e_tdev', ctypes.c_uint32),
        ('e_tpgid', ctypes.c_uint32), ('pbi_nice', ctypes.c_int32),
        ('pbi_start_tvsec', ctypes.c_uint64), ('pbi_start_tvusec', ctypes.c_uint64)
    ]


def load_timebase():
    """真实查询 mach_timebase_info；不可用则返回 None，绝不使用猜测系数。"""
    try:
        libsystem = ctypes.CDLL(None)
        libsystem.mach_timebase_info.argtypes = [ctypes.POINTER(MachTimebase)]
        libsystem.mach_timebase_info.restype = ctypes.c_int
        tb = MachTimebase()
        if libsystem.mach_timebase_info(ctypes.byref(tb)) == 0 and tb.numer > 0 and tb.denom > 0:
            return (int(tb.numer), int(tb.denom))
    except Exception:
        pass
    return None


def load_mach_clock():
    """读取与 ri_proc_start_abstime 同源的 mach_absolute_time；不可用返回 None。"""
    try:
        libsystem = ctypes.CDLL(None)
        fn = libsystem.mach_absolute_time
        fn.argtypes = []
        fn.restype = ctypes.c_uint64
        return fn
    except Exception:
        return None


TIMEBASE = load_timebase()
MACH_ABS_TIME = load_mach_clock()
HELPER_PID = os.getpid()
CALLER_PID_AT_START = os.getppid()
REQUEST_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,32}$')


def read_mach_ticks():
    if MACH_ABS_TIME is None:
        return None
    try:
        value = int(MACH_ABS_TIME())
        return value if value > 0 else None
    except Exception:
        return None


def make_sample_clock(start_ticks, end_ticks, mono_before_ns, mono_after_ns, processes):
    """验证 mach_absolute_time 与 time.monotonic_ns 同域/时间单位一致，并确认进程 startToken 不晚于采样结束。
    仅在真实时基、单调区间、跨时钟换算一致且全部进程 startToken 在该域内时 verified=True；不猜测换算。"""
    if TIMEBASE is None or start_ticks is None or end_ticks is None:
        return None
    num, den = TIMEBASE
    verified = bool(start_ticks > 0 and end_ticks >= start_ticks and mono_after_ns >= mono_before_ns)
    if verified:
        try:
            converted_ns = (end_ticks - start_ticks) * num / den
            mono_delta_ns = mono_after_ns - mono_before_ns
            tolerance_ns = max(5_000_000.0, 0.05 * max(float(converted_ns), float(mono_delta_ns)))
            if abs(float(converted_ns) - float(mono_delta_ns)) > tolerance_ns:
                verified = False
        except Exception:
            verified = False
    if verified:
        for proc in processes or []:
            try:
                st = int(str(proc.get('startToken', '0')))
                if st <= 0 or st > end_ticks:
                    verified = False
                    break
            except Exception:
                verified = False
                break
    return {
        'source': 'mach_absolute_time',
        'unit': 'ticks',
        'startTicks': str(int(start_ticks)),
        'endTicks': str(int(end_ticks)),
        'timebaseNumer': int(num),
        'timebaseDenom': int(den),
        'verified': bool(verified)
    }


def valid_pid(pid):
    return isinstance(pid, int) and not isinstance(pid, bool) and 1 < pid <= MAX_PID


def note_error(state, code):
    safe = code if isinstance(code, str) and re.match(r'^[a-z0-9-]{1,48}$', code) else 'sampler-error'
    if safe in state['codes']:
        return
    if len(state['codes']) >= MAX_ERRORS:
        state['truncated'] = True
        return
    state['codes'].append(safe)
    if len(state['codes']) >= MAX_ERRORS:
        state['truncated'] = True


def read_bsd_identity(pid):
    if not valid_pid(pid):
        return None
    try:
        b = ProcBsdInfo()
        n = libproc.proc_pidinfo(int(pid), PROC_PIDTBSDINFO, 0, ctypes.byref(b), ctypes.sizeof(b))
        if n < ctypes.sizeof(b):
            return None
        actual_pid = int(b.pbi_pid)
        ppid = int(b.pbi_ppid)
        if actual_pid != int(pid) or ppid <= 0 or ppid > MAX_PID:
            return None
        return {
            'pid': actual_pid,
            'ppid': ppid,
            'start': (int(b.pbi_start_tvsec), int(b.pbi_start_tvusec))
        }
    except Exception:
        return None


def read_rusage(pid):
    if TIMEBASE is None or not valid_pid(pid):
        return None
    try:
        rbuf = ctypes.create_string_buffer(2048)
        if libproc.proc_pid_rusage(int(pid), RUSAGE_INFO_V4, rbuf) != 0:
            return None
        vals = struct.unpack_from('<16s' + 'Q' * 31, rbuf.raw)
        user_ticks = int(vals[1]); system_ticks = int(vals[2])
        rss_bytes = int(vals[7])
        start_token = int(vals[9])
        disk_read = int(vals[17]); disk_write = int(vals[18])
        if start_token <= 0 or rss_bytes < 0 or rss_bytes > 10 ** 14:
            return None
        if disk_read < 0 or disk_read > 10 ** 15 or disk_write < 0 or disk_write > 10 ** 15:
            return None
        ns_per_tick_num, ns_per_tick_den = TIMEBASE
        cpu_ms = (user_ticks + system_ticks) * ns_per_tick_num / ns_per_tick_den / 1000000.0
        if not (cpu_ms >= 0 and cpu_ms <= 1e10):
            return None
        return {
            'startToken': str(start_token),
            'cpuTimeMs': round(float(cpu_ms), 4),
            'rssBytes': rss_bytes,
            'diskReadBytes': disk_read,
            'diskWriteBytes': disk_write
        }
    except Exception:
        return None


def read_threads(pid):
    if not valid_pid(pid):
        return None
    try:
        tbuf = ctypes.create_string_buffer(1024)
        n = libproc.proc_pidinfo(int(pid), PROC_PIDTASKINFO, 0, tbuf, ctypes.sizeof(tbuf))
        if n < 96:
            return None
        ti = struct.unpack_from('<QQQQQQiiiiiiiiiiii', tbuf.raw)
        threads = int(ti[15])
        if threads < 0 or threads > 100000:
            return None
        return threads
    except Exception:
        return None


def list_children(pid):
    if not valid_pid(pid):
        return [], False
    try:
        arr = (ctypes.c_int * CHILD_BUF)()
        n = libproc.proc_listchildpids(int(pid), arr, ctypes.sizeof(arr))
        if n <= 0:
            return [], False
        count = min(int(n), CHILD_BUF)
        out = []
        for i in range(count):
            child = int(arr[i])
            if valid_pid(child) and child not in out:
                out.append(child)
        return out, int(n) >= CHILD_BUF
    except Exception:
        return [], False


def read_owned_process(pid, expected_parent, caller_pid):
    """先验证真实归属再读资源；读取前后双复核身份/存活，避免 PID 复用/竞态/伪装。
    返回 (info_or_None, reason_code_or_None)。"""
    if not valid_pid(pid) or pid == HELPER_PID or pid == caller_pid:
        return None, 'not-owned-process'
    pre = read_bsd_identity(pid)
    if pre is None:
        return None, 'process-unavailable'
    if pre['ppid'] != expected_parent:
        return None, 'parent-mismatch'
    pre_r = read_rusage(pid)
    if pre_r is None:
        return None, 'process-race'
    threads = read_threads(pid)
    if threads is None:
        return None, 'process-race'
    post_r = read_rusage(pid)
    post_b = read_bsd_identity(pid)
    if post_r is None or post_b is None:
        return None, 'process-race'
    if post_r['startToken'] != pre_r['startToken']:
        return None, 'process-race'
    if post_b['ppid'] != expected_parent or post_b['pid'] != pid or post_b['start'] != pre['start']:
        return None, 'process-race'
    if post_r['cpuTimeMs'] + 0.0002 < pre_r['cpuTimeMs']:
        return None, 'process-race'
    if post_r['rssBytes'] < 0 or post_r['diskReadBytes'] < 0 or post_r['diskWriteBytes'] < 0:
        return None, 'process-race'
    return {
        'pid': int(pid),
        'parentPid': int(pre['ppid']),
        'startToken': post_r['startToken'],
        'cpuTimeMs': post_r['cpuTimeMs'],
        'rssBytes': post_r['rssBytes'],
        'threads': int(threads),
        'diskReadBytes': post_r['diskReadBytes'],
        'diskWriteBytes': post_r['diskWriteBytes']
    }, None


def helper_overhead():
    if TIMEBASE is None:
        return None
    ru = read_rusage(HELPER_PID)
    threads = read_threads(HELPER_PID)
    if ru is None or threads is None:
        return None
    return {'cpuTimeMs': ru['cpuTimeMs'], 'rssBytes': ru['rssBytes'], 'threads': threads}


def collect_tree(roots, caller_pid, error_state):
    seen = set()
    out = []
    root_owner = {}
    missing_roots = []
    # 先验证所有根的真实 ppid；任何根不是调用方直接子进程（或伪装为 helper/调用方）都拒绝整个请求，
    # 且在验证通过前不读取 rusage/rss/io 等资源字段。
    prevalidated = []
    clean_seen = set()
    for root in roots:
        if root in clean_seen:
            continue
        clean_seen.add(root)
        if root == HELPER_PID or root == caller_pid:
            return None, None, None, 'not-owned-root'
        ident = read_bsd_identity(root)
        if ident is None:
            missing_roots.append(root)
            continue
        if ident['ppid'] != caller_pid:
            return None, None, None, 'not-owned-root'
        prevalidated.append(root)
    queue = [(root, caller_pid, 0, root) for root in prevalidated]
    head = 0
    while head < len(queue):
        pid, expected_parent, depth, root_tag = queue[head]
        head += 1
        if pid in seen:
            continue
        if len(seen) >= MAX_PROCESSES:
            note_error(error_state, 'process-limit')
            error_state['truncated'] = True
            break
        info, reason = read_owned_process(pid, expected_parent, caller_pid)
        if info is None:
            if reason == 'not-owned-process':
                if depth == 0:
                    return None, None, None, 'not-owned-root'
                note_error(error_state, 'invalid-child-pid')
            elif reason == 'parent-mismatch':
                if depth == 0:
                    return None, None, None, 'not-owned-root'
                note_error(error_state, 'child-parent-mismatch')
            elif reason == 'process-unavailable':
                # 后代在发现后自然退出：尚未读取任何资源，忽略即可；根缺失单独记录。
                if depth == 0 and pid not in missing_roots:
                    missing_roots.append(pid)
            else:
                note_error(error_state, reason or 'process-race')
                if depth == 0 and pid not in missing_roots:
                    missing_roots.append(pid)
            continue
        seen.add(pid)
        root_owner[pid] = root_tag
        out.append(info)
        if depth < MAX_DEPTH:
            children, truncated_children = list_children(pid)
            if truncated_children:
                note_error(error_state, 'child-list-limit')
                error_state['truncated'] = True
            for child in children:
                if child == HELPER_PID or child == caller_pid:
                    note_error(error_state, 'invalid-child-pid')
                    continue
                if child not in seen:
                    queue.append((child, pid, depth + 1, root_tag))
        else:
            children, _ = list_children(pid)
            if children:
                note_error(error_state, 'tree-depth-limit')
    # 返回前复核每个已包含根的存活/身份/父关系；若根在采样过程中被复用/退出，丢弃该根整棵结果。
    final_roots = []
    raced_roots = set()
    root_first_tokens = {}
    for info in out:
        if info['pid'] in root_owner and root_owner[info['pid']] == info['pid']:
            root_first_tokens[info['pid']] = info['startToken']
    for root in prevalidated:
        tag_pids = [p for p, tag in root_owner.items() if tag == root]
        if not tag_pids:
            continue
        after = read_bsd_identity(root)
        after_r = read_rusage(root) if after is not None else None
        expected_token = root_first_tokens.get(root)
        if after is None or after['ppid'] != caller_pid or after_r is None or after_r['startToken'] != expected_token:
            raced_roots.add(root)
            note_error(error_state, 'root-race')
            if root not in missing_roots:
                missing_roots.append(root)
        else:
            final_roots.append(root)
    if raced_roots:
        out = [info for info in out if root_owner.get(info['pid']) not in raced_roots]
    return out, missing_roots, error_state, None


def handle(req):
    if not isinstance(req, dict):
        return {'ok': False, 'error': 'request-not-object'}
    cmd = req.get('cmd')
    if cmd == 'quit':
        return {'ok': True, 'bye': True}
    if cmd != 'sample':
        return {'ok': False, 'error': 'unsupported-cmd'}
    if TIMEBASE is None:
        return {'ok': False, 'error': 'timebase-unavailable'}
    caller_pid = req.get('callerPid')
    if not valid_pid(caller_pid):
        return {'ok': False, 'error': 'invalid-caller'}
    if caller_pid != CALLER_PID_AT_START or caller_pid != os.getppid():
        return {'ok': False, 'error': 'caller-mismatch'}
    roots = req.get('roots')
    if not isinstance(roots, list) or len(roots) == 0 or len(roots) > MAX_ROOTS:
        return {'ok': False, 'error': 'invalid-roots'}
    clean = []
    for item in roots:
        if not valid_pid(item) or item == HELPER_PID or item == caller_pid:
            return {'ok': False, 'error': 'invalid-root-pid'}
        if item not in clean:
            clean.append(item)
    error_state = {'codes': [], 'truncated': False}
    # 同一采样窗开始/结束的 mach_absolute_time（与 ri_proc_start_abstime 同域）与 Python 单调时钟交叉校验。
    mono_before_ns = time.monotonic_ns()
    start_ticks = read_mach_ticks()
    processes, missing_roots, _, owner_error = collect_tree(clean, caller_pid, error_state)
    end_ticks = read_mach_ticks()
    mono_after_ns = time.monotonic_ns()
    if owner_error is not None:
        return {'ok': False, 'error': owner_error}
    if error_state['truncated']:
        error_state['truncated'] = True
    return {
        'ok': True,
        'source': 'macos-libproc',
        'platform': sys.platform,
        'method': 'libproc.proc_pid_rusage_v4+proc_pidinfo_bsdinfo_taskinfo+proc_listchildpids',
        'callerPid': int(caller_pid),
        'helperPid': int(HELPER_PID),
        'logicalCpus': os.cpu_count(),
        'processes': processes,
        'missingRoots': sorted(set(missing_roots)),
        'errors': error_state['codes'][:MAX_ERRORS],
        'errorsTruncated': bool(error_state['truncated']),
        'sampleClock': make_sample_clock(start_ticks, end_ticks, mono_before_ns, mono_after_ns, processes),
        'helper': helper_overhead()
    }


def write_json(obj):
    try:
        sys.stdout.write(json.dumps(obj, separators=(',', ':')) + '\n')
        sys.stdout.flush()
        return True
    except (BrokenPipeError, OSError, ValueError):
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 1)
            os.close(devnull)
        except Exception:
            pass
        return False


def main():
    if not write_json({'ready': True, 'timebaseOk': TIMEBASE is not None, 'helperPid': HELPER_PID}):
        return
    while True:
        try:
            line = sys.stdin.readline()
        except (BrokenPipeError, OSError, ValueError):
            break
        if line == '':
            break
        line = line.strip()
        if not line:
            continue
        req_id = None
        out = None
        try:
            req = json.loads(line)
        except Exception:
            req = None
            out = {'ok': False, 'error': 'invalid-json'}
        if out is None:
            if not isinstance(req, dict):
                out = {'ok': False, 'error': 'request-not-object'}
            else:
                raw_id = req.get('requestId')
                if raw_id is not None:
                    if isinstance(raw_id, str) and REQUEST_ID_RE.match(raw_id):
                        req_id = raw_id
                    else:
                        out = {'ok': False, 'error': 'invalid-request-id'}
                if out is None:
                    try:
                        out = handle(req)
                    except Exception:
                        out = {'ok': False, 'error': 'sampler-error'}
                    if isinstance(out, dict) and req_id is not None:
                        out = dict(out)
                        out['requestId'] = req_id
        if not write_json(out):
            break
        if out.get('bye') is True:
            break


if __name__ == '__main__':
    try:
        main()
    except (BrokenPipeError, OSError, ValueError):
        pass
