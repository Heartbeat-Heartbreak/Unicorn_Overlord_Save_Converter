# 圣兽之王 存档转换器 (NS ⇄ PS4)

游戏《圣兽之王》的存档转换工具，可以在 Switch 版和 PS4 版的存档之间双向转换。

![界面](screenshot.png)

## 用法

双击 `switch_save.py` 打开程序（需要 Python 3.8+），输入两个版本的存档文件夹（可拖放目标文件夹到程序内），点击转换按钮，输出结果在脚本同目录下。

## 注意

1. 存档修改有风险，请注意备份。
2. 两个存档文件夹内都应有 `UCGLOBALDATA.DAT` 文件，如果没有，请先运行一次游戏让它自动生成。

```text
  NS SAVE/                          ← 「NS 目标文件夹」
   ├─ UCSAVEFILE00_AUTOSAVE.DAT
   ├─ UCSAVEFILE01.DAT
   ├─ UCSAVEFILE02.DAT
   └─ UCGLOBALDATA.DAT           ← 「这个文件是必需的」
```

```text
  PS4 SAVE/                     ← 「PS4 目标文件夹」
   ├─ GLOBALDATA/
   │  └─ UCGLOBALDATA.DAT        ← 「这个文件是必需的」
   ├─ SAVEDATA0/
   │  └─ UCSAVEFILE.DATA
   ├─ SAVEDATA1/
   │  └─ UCSAVEFILE.DATA
   └─ SAVEDATA2/
      └─ UCSAVEFILE.DATA
```

## Unicorn Overlord Save Converter (NS ⇄ PS4)

A save converter for *Unicorn Overlord* that converts saves between the Switch and PS4 versions in both directions.

### Usage

Run `switch_save.py` (Python 3.8+), choose the save folders of both versions (or drag and drop the folders onto the program), then click the convert button. The result is written next to the script.

### Notes

1. Modifying saves is risky — back up your saves first.
2. Both save folders must contain `UCGLOBALDATA.DAT`. If one is missing, run the game once to generate the file.

```text
  NS SAVE/                          ← "NS target folder"
   ├─ UCSAVEFILE00_AUTOSAVE.DAT
   ├─ UCSAVEFILE01.DAT
   ├─ UCSAVEFILE02.DAT
   └─ UCGLOBALDATA.DAT           ← "this file is required"
```

```text
  PS4 SAVE/                     ← "PS4 target folder"
   ├─ GLOBALDATA/
   │  └─ UCGLOBALDATA.DAT        ← "this file is required"
   ├─ SAVEDATA0/
   │  └─ UCSAVEFILE.DATA
   ├─ SAVEDATA1/
   │  └─ UCSAVEFILE.DATA
   └─ SAVEDATA2/
      └─ UCSAVEFILE.DATA
```

## Credit
感谢 hachi23 的原脚本： <https://github.com/hachi23/unicorn_overlord_pc/blob/main/scripts/switch_save.py>。
感谢蓝色大肥鱼的协助。
License: GPL-2.0-or-later. Not affiliated with Vanillaware / ATLUS / SEGA.
