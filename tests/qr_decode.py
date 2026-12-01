"""verify_8a.py의 보조 파일: 서버가 돌려주는 QR 이미지(SVG)에서 주소 글자를 읽는다.

이 환경에는 QR을 읽는 라이브러리가 없어서 최소한으로 만들었다.
- 지원 범위: 버전 1~40, 모든 오류 정정 수준, 숫자/영숫자/바이트 모드. segno가 같은 버전에서
  오류 정정 수준을 올려 만들 수 있어서(boost_error), 수준은 하나씩 시도해 읽는다.
- 블록 구조 표와 정렬 패턴 위치는 이미 설치된 segno(서버 의존 라이브러리)의 표를 쓴다.
- 깨끗한 SVG만 읽으므로 오류 정정은 하지 않는다.
- 카메라로 찍는 흐름이 아니라 SVG의 칸을 직접 읽는 것이다.
"""
import re

from segno import consts as _consts

def _matrix_from_svg(svg):
    m = re.search(r'<g transform="scale\((\d+)\)">', svg)
    scale = int(m.group(1)) if m else 1
    w = int(re.search(r'<svg[^>]*\bwidth="(\d+)"', svg).group(1)) // scale
    # 배경 경로 다음의 qrline 경로가 어두운 칸이다.
    d = re.search(r'class="qrline"[^>]*\sd="([^"]+)"', svg).group(1)
    border = 4
    size = w - 2 * border
    mat = [[0] * size for _ in range(size)]
    x = y = 0.0
    for cmd, a, b in re.findall(r"([Mmhv])\s*(-?[\d.]+)(?:[ ,]+(-?[\d.]+))?", d):
        a = float(a)
        if cmd == "M":
            x, y = a, float(b)
        elif cmd == "m":
            x, y = x + a, y + float(b)
        elif cmd == "h":
            row = int(y) - border
            for c in range(int(x) - border, int(x + a) - border):
                mat[row][c] = 1
            x += a
        elif cmd == "v":
            x_, col = int(x) - border, int(x) - border
            for r in range(int(y) - border, int(y + a) - border):
                mat[r][col] = 1
            y += a
    return mat


def _function_mask(version, size):
    f = [[False] * size for _ in range(size)]

    def box(r0, c0, r1, c1):
        for r in range(max(r0, 0), min(r1, size - 1) + 1):
            for c in range(max(c0, 0), min(c1, size - 1) + 1):
                f[r][c] = True

    box(0, 0, 8, 8)
    box(0, size - 8, 8, size - 1)
    box(size - 8, 0, size - 1, 8)
    for i in range(size):
        f[6][i] = f[i][6] = True
    pos = [] if version == 1 else list(_consts.ALIGNMENT_POS[version - 2])
    if version >= 7:
        box(0, size - 11, 5, size - 9)
        box(size - 11, 0, size - 9, 5)
    for r in pos:
        for c in pos:
            if (r <= 8 and c <= 8) or (r <= 8 and c >= size - 9) or (r >= size - 9 and c <= 8):
                continue
            box(r - 2, c - 2, r + 2, c + 2)
    return f


def _bits(mat, func, mask):
    size = len(mat)
    out = []
    col = size - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if func[r][c]:
                    continue
                bit = mat[r][c]
                cond = [(r + c) % 2 == 0, r % 2 == 0, c % 3 == 0, (r + c) % 3 == 0,
                        (r // 2 + c // 3) % 2 == 0, (r * c) % 2 + (r * c) % 3 == 0,
                        ((r * c) % 2 + (r * c) % 3) % 2 == 0, ((r + c) % 2 + (r * c) % 3) % 2 == 0][mask]
                out.append(bit ^ 1 if cond else bit)
        up = not up
        col -= 2
    return out


_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def _parse_segments(stream, version):
    """숫자, 영숫자, 바이트 모드가 섞여 있어도 읽는다. (segno가 글자에 따라 섞어 쓴다.)"""
    small = version < 10
    pos = 0
    out = bytearray()
    while pos + 4 <= len(stream):
        mode = stream[pos:pos + 4]
        pos += 4
        if mode == "0000":
            break
        if mode == "0100":
            nb = 8 if small else 16
            n = int(stream[pos:pos + nb], 2); pos += nb
            chunk = stream[pos:pos + 8 * n]; pos += 8 * n
            if len(chunk) != 8 * n:
                raise ValueError("바이트 구간이 짧다")
            out += bytes(int(chunk[i:i + 8], 2) for i in range(0, len(chunk), 8))
        elif mode == "0010":
            nb = 9 if small else 11
            n = int(stream[pos:pos + nb], 2); pos += nb
            txt = ""
            for _ in range(n // 2):
                v = int(stream[pos:pos + 11], 2); pos += 11
                txt += _ALNUM[v // 45] + _ALNUM[v % 45]
            if n % 2:
                txt += _ALNUM[int(stream[pos:pos + 6], 2)]; pos += 6
            out += txt.encode()
        elif mode == "0001":
            nb = 10 if small else 12
            n = int(stream[pos:pos + nb], 2); pos += nb
            txt = ""
            for _ in range(n // 3):
                txt += f"{int(stream[pos:pos + 10], 2):03d}"; pos += 10
            if n % 3 == 2:
                txt += f"{int(stream[pos:pos + 7], 2):02d}"; pos += 7
            elif n % 3 == 1:
                txt += f"{int(stream[pos:pos + 4], 2):d}"; pos += 4
            out += txt.encode()
        else:
            raise ValueError("모르는 모드")
    return out.decode("utf-8")


def decode_svg(svg):
    mat = _matrix_from_svg(svg)
    size = len(mat)
    version = (size - 17) // 4
    func = _function_mask(version, size)
    last_err = None
    for level, groups in _consts.ECC[version].items():
        blocks = [g.num_data for g in groups for _ in range(g.num_blocks)]
        for mask in range(8):
            bits = _bits(mat, func, mask)
            cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
            # 데이터 코드워드 풀기 (블록 사이에 끼워 넣은 순서를 되돌린다)
            data = [[] for _ in blocks]
            idx = 0
            for i in range(max(blocks)):
                for b, n in enumerate(blocks):
                    if i < n:
                        data[b].append(cw[idx])
                        idx += 1
            stream = "".join(f"{x:08b}" for blk in data for x in blk)
            try:
                text = _parse_segments(stream, version)
            except (ValueError, IndexError) as e:
                last_err = e
                continue
            if text.startswith("http"):
                return text
    raise ValueError(f"QR을 읽지 못했다: {last_err}")
