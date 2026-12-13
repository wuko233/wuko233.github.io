---
title: Redmi Note 11T Pro（xaga）免解锁 BL 获取临时 Root 指南
date: 2026-12-13
slug: xaga-temp-root
image: cover.jpeg
description: 记录 Redmi Note 11T Pro（xaga / MIUI 13）基于 CVE-2026-43284 免解锁 Bootloader 获取 KernelSU 临时 Root 的完整步骤与本地改包脚本。
categories:
    - Android
tags:
    - 手机
    - Android
    - Root
    - KernelSU
    - MIUI
    - xaga
---

> 本文记录一套**不解锁 Bootloader、不刷机、不修改任何分区**的临时 Root 方案。所有改动仅停留在内存页缓存中，重启后系统自动恢复原样。
>
> 为避免分发第三方二进制安装包及签名信任问题，本文仅提供操作步骤与本地改包脚本（[下载 patch_minSdk.py](patch_minSdk.py)），由读者自行基于上游原包在本地重打包并签名。

> **免责声明**：本文内容仅用于个人自有设备的技术学习与研究，操作前请务必备份重要数据，由此产生的一切后果由操作者自行承担。

---

## 前言

最近看到华为那个第三方墨水屏手机壳，很眼馋，买回来了几个来折腾。

因为这台机器[xiaomi xaga](https://blog.wuko.top/posts/2023/02/02/xiaomi-xaga-%E8%B4%AD%E6%9C%BA%E4%B8%8E%E4%BD%BF%E7%94%A8%E4%BD%93%E9%AA%8C.html/)原系统不支持发送自定义的nfc信号字节，所以打算整个root从底层解决问题。看了一圈CVE，挑中了这个经典的额`CVE-2026-43284 / DirtyFrag`。

如果有同款机子同款系统的朋友，把本博文地址直接复制粘贴给你的Agent Harness插上手机开启adb就可以一键刷了，真方便啊AI（

**免责声明**：本文内容仅用于个人自有设备的技术学习与研究，操作前请务必备份重要数据，由此产生的一切后果由操作者自行承担。

---

## 一、适用环境

以下环境已在本人手机上实机验证通过。**其他机型、其他 MIUI / HyperOS 版本、其他内核或安全补丁版本均未测试，请勿直接照搬。**

| 项目 | 实测环境 |
| --- | --- |
| 机型 | Redmi Note 11T Pro |
| 代号 / 型号 | `xaga` / `22041216C` |
| 平台 | MediaTek MT6895（天玑 8100） |
| 系统 | MIUI `V13.0.11.0.SLOCNXM` |
| Android 版本 | 12 / API 31 |
| 安全补丁 | `2022-07-01` |
| 内核版本 | `5.10.66-android12-9-00001-g41ff3fa8fff9-ab8171928` |
| KMI | `android12-5.10` |
| Bootloader | **保持锁定** |

内核版本与 KMI 是最关键的匹配条件，可在「设置 → 关于手机」或通过 `adb shell uname -r` 核对。

**最终效果**：KernelSU 以 `LKM` / 越狱模式运行，可为授权应用提供 root；Bootloader 保持 `locked`、verified boot 保持 `green`、SELinux 保持 `Enforcing`。

---

## 二、原理简述

本方案基于上游 [`diabl0w/DFRoot`](https://github.com/diabl0w/DFRoot)（利用内核漏洞 **CVE-2026-43284 / DirtyFrag**）：

1. 应用通过 `IpSecManager` 建立 ESP-in-UDP 转换，配合 `splice()` 将只读文件的页缓存挂入网络包；
2. 内核在接收侧原地解密时改写页缓存，从而在无写权限的情况下修改只读系统库在内存中的副本；
3. 借此注入 shellcode，由 `init` 触发加载对应 KMI 的内核模块 `dfroot.ko`；
4. 模块拉起 KernelSU 的 `ksud` 守护进程后自行卸载，整个过程不写入磁盘分区。

适配本机的关键只有两件事：
- 上游 DFRoot 安装包默认 `minSdkVersion = 32`（Android 12L+），需将 `AndroidManifest.xml` 中的 `minSdkVersion` 改为 **31** 才能在 Android 12 上安装；
- MIUI 会拦截应用读取已安装应用列表，需通过 `appops` 放开权限，DFRoot 才能识别到 KernelSU。

---

## 三、准备清单

### 手机侧

- 符合上表环境的设备，已开启「开发者选项」和「USB 调试」
- **KernelSU v3.3.1**（包名 `me.weishu.kernelsu`，版本号 `32680-5`，需自带 `lib/arm64-v8a/libksud.so`），可从 [KernelSU Releases](https://github.com/tiann/KernelSU/releases) 获取

### 电脑侧（仅首次准备与改包需要）

- **上游原包**：`DFRoot_4.7-rubens.apk`（含 `libbase` fallback 与 8 个预编译 KMI 内核模块）
  - 原包 SHA-256：`47564c917273b193faf232391023756a6363180f423f11686a76acdb5063bede`
  - 下载来源：[noctide/redmi-k50-temp-root · apk/DFRoot_4.7-rubens.apk](https://github.com/noctide/redmi-k50-temp-root/blob/main/apk/DFRoot_4.7-rubens.apk)

- **本地改包脚本**：[点击下载 patch_minSdk.py](patch_minSdk.py)（也可在文末附录展开查看完整源码）
- **工具链**：
  - `adb`（Android SDK Platform Tools）
  - Python 3
  - JDK（提供 `java` 和 `keytool`）
  - Android SDK `build-tools`（提供 `aapt`、`zipalign`、`apksigner`）
- 数据线（首次准备建议直接使用 USB，比无线调试省事）

---

## 四、本地改包（适配 Android 12）

先核对上游原包的 SHA-256，确认与上文一致后，运行 [patch_minSdk.py](patch_minSdk.py) 将 `minSdkVersion` 从 `32` 改为 `31` 并完成对齐与本地签名：

```bash
# 若已配置 ANDROID_SDK_ROOT 或 ANDROID_HOME，可直接运行：
python patch_minSdk.py \
    --input DFRoot_4.7-rubens.apk \
    --output DFRoot_4.7-rubens_api31.apk

# 若未配置环境变量，手动指定 build-tools 目录：
python patch_minSdk.py \
    --input DFRoot_4.7-rubens.apk \
    --output DFRoot_4.7-rubens_api31.apk \
    --build-tools "/path/to/Android/Sdk/build-tools/35.0.1"
```

脚本仅修改 `AndroidManifest.xml` 中的 `minSdkVersion` 字段，`libdfroot.so`、`libbootstrap.so`、`classes.dex`、`resources.arsc` 均保持原样；签名密钥在临时目录现场生成并在结束后自动销毁。完成后脚本会自动执行 `apksigner verify`、`zipalign -c` 与 `aapt dump badging` 校验，看到 `sdkVersion:'31'` 即表示改包成功。

---

## 五、一次性准备

以下命令在电脑上执行（支持 Windows PowerShell / CMD、macOS、Linux）：

```bash
# 1) 确认设备连接
adb devices

# 2) 安装 KernelSU v3.3.1（若已安装可跳过）
adb install -r KernelSU_v3.3.1.apk

# 3) 安装本地改包后的 DFRoot（若 MIUI 弹窗确认，请在手机上点允许）
adb install -r DFRoot_4.7-rubens_api31.apk

# 4) 放开 MIUI「获取应用列表」限制，否则 DFRoot 识别不到 SU 管理器
adb shell appops set df.root 10022 allow

# 5) 确认权限已生效（应能看到 10022: allow）
adb shell "appops get df.root | grep 10022"
```

> 若此前安装过其他签名版本的 DFRoot，请先执行 `adb uninstall df.root` 再安装。`appops` 配置保存在 `/data` 中，重启不会丢失；但**重装 APK 会变更应用 UID，必须重新执行第 4 步**。

---

## 六、获取临时 Root 与验证

1. 在手机上打开 **DFRoot**；
2. 确认顶部 `Select a SU Manager` 已识别到 **KernelSU**，且 `LAUNCH ROOT` 按钮可点击；
3. 点击一次 **LAUNCH ROOT**，等待约 10～70 秒。进度条停在 0% 属于日志显示映射问题，**不要重复点击**；
4. 正常情况下，界面日志会依次输出类似信息：

```text
=== setup ===
found ko_target: /vendor/lib64/libbinderdebug.so

=== exploit (patching files) ===
patch: crash_dump64 <- splicehelper (1488 bytes)
patched 1488 bytes to /apex/com.android.runtime/bin/crash_dump64+0x0
Using KMI: android12-5.10
patch: /vendor/lib64/libbinderdebug.so <- dfroot.ko (14496 bytes)

=== init ===
Triggering hook...
ksud start: SUCCESS
```

### 验证结果

打开 **KernelSU** 管理器，首页应显示：

- `Working [Jailbreak mode]`
- 工作模式：`LKM`
- 版本：`v3.3.1 (32680-5)`
- Kernel version 与本机内核一致

> **不要用 `adb shell su` 判断是否成功**：越狱模式下 `su` 不会挂载到 `/system/bin/su`，仅在被 KernelSU 授权的应用上下文中可用；`/proc/modules` 中看不到 `dfroot` 也是正常现象（模块初始化完成后会自卸载）。

### 实机提权后系统状态

| 检查项 | 结果 |
| --- | --- |
| `ro.secureboot.lockstate` | `locked` |
| `ro.boot.verifiedbootstate` | `green` |
| `getenforce` | `Enforcing` |
| 系统分区 / 数据 | 未修改，页缓存改动已还原 |
| Root 持久性 | **仅本次开机有效** |

---

## 七、重启之后如何再次获取

重启后临时 Root 会自动失效，这是设计行为；由于 APK、KernelSU 和 `appops` 权限均保留在 `/data` 中，理论上**无需再次连接电脑**：

- **手动获取（推荐）**：打开 DFRoot → 确认已识别 KernelSU → 点击 `LAUNCH ROOT`。
- **开机自启**：DFRoot 设置中提供 `Start at Boot` 选项，但**本文未实测该选项的稳定性**，建议先多次手动确认稳定后再谨慎尝试。
- **重装 APK 后补权**：如果重新安装了 DFRoot 导致按钮变灰或提示 `Select a SU Manager`，可重新用电脑执行 `appops`，或在手机上通过 Shizuku（`rish`）、aShell、LADB 等本地 shell 工具执行：

```bash
appops set df.root 10022 allow
```

---

## 八、注意事项与免责声明

- **不要升级系统或安装 OTA**：新版安全补丁会修复 CVE-2026-43284，导致本方案永久失效。
- **安全与隐私**：仅向可信应用授予 KernelSU Root 权限；Root 生效期间谨慎使用支付与银行类应用。
- **稳定性边界**：内核漏洞利用本身不保证 100% 成功，存在触发重启、崩溃或数据损坏的风险；请勿将 KernelSU 模块安装与开机自启同时折腾，并确保 `/data` 留有足够剩余空间。
- **免责声明**：本文内容仅用于个人自有设备的技术学习与研究，操作前请务必备份重要数据，由此产生的一切后果由操作者自行承担。

---

### 尾

也是刷上了，每次重启后手动点一次RUN就可以获取root。最后看看我折腾完就吃灰的墨水屏吧：

![inkHolo](inkScr.jpg)

---

## 附录：完整改包脚本 `patch_minSdk.py`

可直接 [点击下载 patch_minSdk.py](patch_minSdk.py)，或展开下方折叠块查看并复制完整代码：

<details>
<summary>展开查看完整脚本 patch_minSdk.py</summary>

```python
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
```

</details>
