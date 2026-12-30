"""Offline Davis trade scenario for four identified 525-player roster revisions.

Input and output are decompressed roster bytes. No file operations or supplied
game records. The digest pairs pin the supported input and expected result.
"""

from hashlib import sha256
import struct

_VERSIONS = (
    ("base525",
     "af50705b23afba2a67b0a857a16ae6d1677091ae5c680bb6ae8a3536e6bcb205",
     "b74268404e99cc03c2e7fb14aa3a84023a588bc26671dadbc6155970dabfd53d"),
    ("r7",
     "88d66c3a2fc44287926f70ad02b7cd87038b90f90dd80055bdf761bb7457d6cd",
     "e39b82517d1cda438e0fef83a98a241a3396148d08c0e9532178d406b17bce0e"),
    ("r8",
     "24781a709fd6129fe27c6a179a424bebfbc0bfb82319f89f373684e51a1626f1",
     "bbc56f2b1efc7a71eae288d2a3cfdd80941a41cfe6fc0476ede3c606b37237b1"),
    ("r9",
     "442bb78a50987adb71a5fd19e668847dc82c3d66114d52dd51e64d0b8969cc87",
     "55fe2a2f33efe2a34f044a27c3fbb0c878d6644742053eb10cb405db7c6279ba"),
)
BASES: dict[str, str] = {source: label for label, source, _ in _VERSIONS}
TARGETS: dict[str, str] = {source: target for _, source, target in _VERSIONS}

RAW_SIZE = 5_278_816
_TEAM_START = 0x2080E0
_TEAM_STRIDE = 1272
_TEAMS = range(30)
_GSW, _WAS = 28, 29
_PLAYER_START = 0x9F50
_PLAYER_STRIDE = 576
_PLAYER_COUNT = 3414
# The main 18 slots, the 16- and 10-player lists, then five starting units.
_LISTS = ((0, 18), (280, 16), (416, 10), (496, 5), (536, 5),
          (576, 5), (616, 5), (656, 5))
_FREE_START = 0x204590
_FREE_COUNT = _FREE_START + 1000 * 8
_JERSEY_MASK = 127 << 5

# Player row IDs are shared across these four roster revisions.
_DAVIS, _GREEN, _PORZINGIS, _MOODY = 197, 422, 228, 913
_RELEASE = (1148, 1169)  # Felix Okpara, John Ukomadu, in that order.
_NUMBERS = {_PORZINGIS: 6, _MOODY: 40}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _team(index):
    return _TEAM_START + index * _TEAM_STRIDE


def _player(row):
    return _PLAYER_START + row * _PLAYER_STRIDE


def _read_ref(buf, at):
    delta, reserved = struct.unpack_from("<iI", buf, at)
    _require(reserved == 0, f"引用的保留字段异常，位置 {at}")
    if delta == 0:
        return 0
    target = at + delta - 1
    _require(0 < target < len(buf), f"引用越界，位置 {at}")
    return target


def _write_ref(buf, at, target):
    struct.pack_into("<i", buf, at, target - at + 1 if target else 0)


def _row(buf, slot):
    index, remainder = divmod(_read_ref(buf, slot) - _PLAYER_START, _PLAYER_STRIDE)
    _require(not remainder and 0 <= index < _PLAYER_COUNT, f"球员引用异常，位置 {slot}")
    return index


def _slots(root):
    for offset, capacity in _LISTS:
        for j in range(capacity):
            yield root + offset + j * 8, j


def _read(buf, active_count, free_count):
    """Check all rosters, lineups, reverse links and the separate free agent pool."""
    squads = {}
    assigned = set()
    for team in _TEAMS:
        root = _team(team)
        count = buf[root + 225]
        _require(16 <= count <= 18, f"球队 {team} 人数异常")
        rows = [_row(buf, root + j * 8) for j in range(count)]
        for at, j in _slots(root):
            expected = _player(rows[j]) if j < count else 0
            _require(_read_ref(buf, at) == expected, f"球队 {team} 轮换或空槽异常")
        for row in rows:
            _require(row not in assigned, f"球员 {row} 重复入队")
            assigned.add(row)
            p = _player(row)
            _require(_read_ref(buf, p+32) == _read_ref(buf, p+376) == root,
                     f"球员 {row} 的归属不一致")
        squads[team] = rows
    _require(len(assigned) == active_count, "球队总人数异常")
    team_addresses = {_team(t) for t in _TEAMS}
    linked = {i for i in range(_PLAYER_COUNT)
              if _read_ref(buf, _player(i)+32) in team_addresses}
    _require(linked == assigned, "存在未列入球队的归属引用")
    _require(_read_ref(buf, 0x78) == _FREE_START and
             _read_ref(buf, 0x88) == _FREE_COUNT + 8, "自由球员表边界异常")
    _require(struct.unpack_from("<II", buf, _FREE_COUNT) == (free_count, 0),
             "自由球员人数异常")
    end = _FREE_START + 8 * free_count
    _require(not any(buf[end:_FREE_COUNT]), "自由球员表尾部已占用")
    free = [_row(buf, at) for at in range(_FREE_START, end, 8)]
    _require(len(set(free)) == free_count and assigned.isdisjoint(free),
             "自由球员重复或仍在球队中")
    for row in free:
        p = _player(row)
        _require(_read_ref(buf, p+32) == _read_ref(buf, p+376) == 0,
                 f"自由球员 {row} 仍有球队引用")
    return squads, free


def _plan(squads):
    """Specify incoming slots and preserve the relative order of all teammates."""
    west, east = squads[_GSW], squads[_WAS]
    _require(len(west) == len(east) == 18 and west[4] == _GREEN and
             {_PORZINGIS, _MOODY} <= set(west[5:]) and east[3] == _DAVIS and
             tuple(east[-2:]) == _RELEASE, "交易前的球队或轮换位置不匹配")
    west = [i for i in west if i not in (_GREEN, _PORZINGIS, _MOODY)]
    west.insert(4, _DAVIS)
    east = [i for i in east if i not in (_DAVIS, *_RELEASE)]
    east.insert(3, _GREEN)
    east[5:5] = [_PORZINGIS, _MOODY]
    _require(len(west) == 16 and len(east) == 18, "交易后球队人数异常")
    return {_GSW: west, _WAS: east}


def _number(buf, row):
    return (struct.unpack_from("<H", buf, _player(row)+49)[0] & _JERSEY_MASK) >> 5


def _trade(raw):
    squads, free = _read(raw, 525, 166)
    changes = _plan(squads)
    out = bytearray(raw)
    for team, rows in changes.items():
        root = _team(team)
        out[root+225] = len(rows)
        for at, j in _slots(root):
            _write_ref(out, at, _player(rows[j]) if j < len(rows) else 0)
        for row in rows:
            if row not in squads[team]:
                for offset in (32, 376):
                    _write_ref(out, _player(row)+offset, root)
    for j, row in enumerate(_RELEASE, len(free)):
        for offset in (32, 376):
            _write_ref(out, _player(row)+offset, 0)
        _write_ref(out, _FREE_START + j*8, _player(row))
    struct.pack_into("<I", out, _FREE_COUNT, len(free)+len(_RELEASE))
    # Existing 0/00 pairs share an encoding. Check only the incoming numbers.
    for row, number in _NUMBERS.items():
        at = _player(row)+49
        prev = struct.unpack_from("<H", out, at)[0]
        struct.pack_into("<H", out, at, (prev & ~_JERSEY_MASK) | (number << 5))
    for team, rows in changes.items():
        numbers = [_number(out, i) for i in rows]
        for i in set(rows) - set(squads[team]):
            _require(numbers.count(_number(out, i)) == 1, f"球员 {i} 转入后号码冲突")
    result = _read(out, 523, 168)
    _require(result == (squads | changes, free + list(_RELEASE)), "交易后的名单核对失败")
    return bytes(out)


def apply(raw: bytes) -> bytes:
    """Return an updated roster, leave matching results intact, or raise ValueError."""
    _require(isinstance(raw, bytes) and len(raw) == RAW_SIZE, "请提供解压后的受支持名单")
    source = sha256(raw).hexdigest()
    if source in TARGETS.values():
        return raw
    _require(source in BASES, "未识别的交易前名单版本，无法应用此次交易")
    updated = _trade(raw)
    _require(sha256(updated).hexdigest() == TARGETS[source], "交易后的名单摘要与预期不符")
    return updated
