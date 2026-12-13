#!/usr/bin/env python3
"""将上游含 libbase fallback 的 DFRoot APK 的 minSdkVersion 从 32 改为 31 并重签名。

用法示例：
  python patch_minSdk.py \
      --input DFRoot_4.7-rubens.apk \
      --output DFRoot_4.7-rubens_api31.apk

  # 若未设置 ANDROID_SDK_ROOT / ANDROID_HOME，可手动指定 build-tools 目录：
  python patch_minSdk.py \
      --input DFRoot_4.7-rubens.apk \
      --output DFRoot_4.7-rubens_api31.apk \
      --build-tools "/path/to/Android/Sdk/build-tools/35.0.1"

仅修改 AndroidManifest.xml 中的 minSdkVersion（32 -> 31）以适配 Android 12，
不改动利用链载荷（libdfroot.so、libbootstrap.so、classes.dex、resources.arsc）。
签名密钥默认在临时目录现场生成，结束后自动清理。
"""
import argparse
import hashlib
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# AXML 中 Res_value: size=8, res0=0, dataType=INT_DEC(0x10), data=32
MINSDK_32 = bytes([0x08, 0x00, 0x00, 0x10, 32, 0, 0, 0])
SIG_SUFFIXES = {".SF", ".RSA", ".DSA", ".EC", ".MF"}


def run(cmd, **kw):
    secret_flags = {"-storepass", "-keypass", "--ks-pass", "--key-pass"}
    shown, hide_next = [], False
    for c in cmd:
        v = str(c)
        if hide_next:
            shown.append("***")
            hide_next = False
        elif v.startswith("pass:"):
            shown.append("pass:***")
        else:
            shown.append(v)
        if v in secret_flags:
            hide_next = True
    print("  $", " ".join(shown), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def version_key(path: Path):
    nums = [int(x) for x in re.findall(r"\d+", path.name)]
    return tuple(nums) if nums else (0,)


def find_build_tools(explicit: str | None) -> Path:
    if explicit:
        bt = Path(explicit).expanduser().resolve()
        if bt.is_dir():
            return bt
        sys.exit(f"指定的 build-tools 目录不存在: {bt}")

    for env in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        val = os.environ.get(env, "").strip()
        if not val:
            continue
        bt_root = Path(val).expanduser() / "build-tools"
        if bt_root.is_dir():
            candidates = [p for p in bt_root.iterdir() if p.is_dir()]
            if candidates:
                return sorted(candidates, key=version_key)[-1]

    sys.exit("未找到 Android SDK build-tools，请设置 ANDROID_SDK_ROOT 或通过 --build-tools 指定目录")


def tool(bt: Path, name: str, jar: bool = False):
    """定位 build-tools 中的工具。"""
    if jar:
        p = bt / "lib" / name
        if not p.is_file():
            sys.exit(f"在 {bt / 'lib'} 下找不到 {name}，请检查 build-tools 目录是否完整")
        java = shutil.which("java")
        if not java:
            sys.exit("找不到 java，请安装 JDK 并将其加入 PATH")
        return [java, "-jar", str(p)]

    for suffix in ("", ".exe", ".bat"):
        p = bt / (name + suffix)
        if p.is_file():
            return [str(p)]

    found = shutil.which(name)
    if not found:
        sys.exit(f"找不到 {name}，请用 --build-tools 指定 Android SDK build-tools 目录")
    return [found]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--input", required=True, help="上游 APK（minSdk=32，含 libbase fallback）")
    ap.add_argument("--output", required=True, help="输出的改包 APK 路径")
    ap.add_argument("--build-tools", default=None,
                    help="Android SDK build-tools 目录；默认从 ANDROID_SDK_ROOT / ANDROID_HOME 自动查找")
    ap.add_argument("--keystore", default=None, help="已有 keystore 路径（不提供则现场临时生成）")
    ap.add_argument("--storepass", default=None, help="keystore 密码")
    ap.add_argument("--keypass", default=None, help="key 密码")
    args = ap.parse_args()

    bt = find_build_tools(args.build_tools)
    src, out = Path(args.input).resolve(), Path(args.output).resolve()
    if not src.is_file():
        sys.exit(f"输入文件不存在: {src}")
    out.parent.mkdir(parents=True, exist_ok=True)

    aapt = tool(bt, "aapt")
    zipalign = tool(bt, "zipalign")
    apksigner = tool(bt, "apksigner.jar", jar=True)
    keytool = shutil.which("keytool")

    with tempfile.TemporaryDirectory(prefix="dfroot_patch_") as td:
        t = Path(td)
        work = t / "unpacked"

        print("=== 1/6 解包 ===")
        with zipfile.ZipFile(src) as z:
            z.extractall(work)

        print("=== 2/6 修改 minSdkVersion (32 -> 31) ===")
        manifest = work / "AndroidManifest.xml"
        if not manifest.is_file():
            sys.exit("APK 中缺少 AndroidManifest.xml")
        d = bytearray(manifest.read_bytes())
        hits = [
            i for i in range(len(d) - len(MINSDK_32) + 1)
            if d[i:i + len(MINSDK_32)] == MINSDK_32
        ]
        if len(hits) != 1:
            sys.exit(f"AXML 中 INT_DEC(32) 命中 {len(hits)} 次（预期 1 次），请确认输入 APK 版本是否正确")
        off = hits[0] + 4
        struct.pack_into("<I", d, off, 31)
        manifest.write_bytes(bytes(d))
        print(f"  patched at 0x{off:x}")

        print("=== 3/6 清除旧签名并重打包（全部 Stored） ===")
        meta = work / "META-INF"
        if meta.is_dir():
            for f in meta.iterdir():
                if f.is_file() and f.suffix.upper() in SIG_SUFFIXES:
                    f.unlink()
        unsigned = t / "unsigned.apk"
        with zipfile.ZipFile(unsigned, "w", compression=zipfile.ZIP_STORED) as z:
            for f in sorted(work.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(work).as_posix())

        print("=== 4/6 zipalign 对齐 ===")
        aligned = t / "aligned.apk"
        run(zipalign + ["-p", "-f", "4", str(unsigned), str(aligned)])

        print("=== 5/6 生成密钥并签名（v1 + v2） ===")
        ks = Path(args.keystore).resolve() if args.keystore else t / "local.jks"
        storepass = args.storepass or secrets.token_hex(16)
        keypass = args.keypass or storepass
        if not ks.exists():
            if not keytool:
                sys.exit("找不到 keytool，请安装 JDK 并将其加入 PATH")
            run([
                keytool, "-genkeypair", "-keystore", str(ks), "-alias", "dfroot",
                "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
                "-storepass", storepass, "-keypass", keypass,
                "-dname", "CN=DFRoot Local Build, OU=Local, O=Local, L=NA, S=NA, C=CN",
            ], stdout=subprocess.DEVNULL)
        run(apksigner + [
            "sign", "--ks", str(ks),
            "--ks-pass", f"pass:{storepass}",
            "--key-pass", f"pass:{keypass}",
            "--min-sdk-version", "24",
            "--v1-signing-enabled", "true",
            "--v2-signing-enabled", "true",
            "--v3-signing-enabled", "false",
            "--out", str(out), str(aligned),
        ])

        print("=== 6/6 校验产物 ===")
        run(apksigner + ["verify", "--verbose", "--min-sdk-version", "31", str(out)],
            stdout=subprocess.DEVNULL)
        run(zipalign + ["-c", "-p", "4", str(out)])
        badging = subprocess.run(
            aapt + ["dump", "badging", str(out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
        ).stdout
        for line in badging.splitlines():
            if line.startswith("sdkVersion:") or line.startswith("targetSdkVersion:"):
                print(" ", line)

    print(f"\n完成: {out}")
    print(f"SHA256: {sha256(out)}")


if __name__ == "__main__":
    main()
