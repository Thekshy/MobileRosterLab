# MobileRosterLab

## r10 交易体验版

[下载最新增量工具](https://github.com/Thekshy/MobileRosterLab/releases/latest/download/MobileRosterLab-Update.zip) · [版本说明](https://github.com/Thekshy/MobileRosterLab/releases/latest) · [图形窗口和命令行用法](docs/trades.md)

已有 **base525、r7、r8 或 r9** 的 525 人版本，可以在电脑上用 Python 3.10 或更新版本生成新的主 OBB。完整解压工具后，打开系统对应的 `交易更新.command` 或 `交易更新.cmd`，在窗口中选本地的主 OBB 或 r9 ZIP。程序会先识别版本，另存并复核结果，原文件保持不变。

这次根据 2026 年 12 月 30 日的交易消息预览戴维斯加盟勇士。更新只调整默认名单，保留输入版本的照片和模型。需自备兼容的游戏数据。初始 98.0.2 名单不能直接使用本次交易工具。此仓库没有安装包或游戏资源。

## 名单与素材工具

一套离线的篮球名单编辑工具，面向 NBA 2K20 Mobile 安卓 98.0.2 的一种名单布局。社区成员可以用 CSV 提交属性修订和素材来源，在各自的电脑上预览更改、另存副本。

- 支持检查球员姓名、位置、记录号与属性，批量更新指定列。
- 支持登记面补作者、原帖和许可证明。工具不会下载模型或上传文件。
- `roster.py` 处理独立名单，`update.py` 在指定版本的主文件副本上应用交易。面补检查只读，不提取贴图。整包安装、面部建模、存档读写和总评自动换算均在工具范围外。

## 三十秒试用

在项目根目录打开终端，使用 Python 3.10 或更新版本。只需标准库。以下命令使用虚构样例，可离线执行。

```sh
python3 roster.py check examples/players.csv examples/assets.csv
python3 roster.py check examples/attributes.csv examples/assets.csv
python3 -m unittest discover -s tests -v
```

第一张表演示三分和行进扣篮，第二张表覆盖全部 42 个槽位。样例数据只用于验证格式。

## 处理本地名单

1. 在 `local/` 下保留自己有权使用的名单副本。工具接受指定布局的原始数据或单个带 ZLIB 头的名单文件，扩展名须为 `.dat`、`.bin` 或 `.iff`。文件布局见 [数据格式](docs/format.md)。
2. 运行 `inspect` 读取需要修改的记录。下面用 0 和 1 举例。根据输出将记录号、姓名、位置和目标数据写入自己的 `local/changes.csv`，保留表头。不要直接套用示例球员。
3. 运行 `preview`，核对每项变更，记录输出中的 `source_sha256` 和 `plan_sha256`。

```sh
python3 roster.py inspect local/base.dat 0 1
python3 roster.py preview local/changes.csv local/base.dat
```

4. 将下一条命令中的两个大写占位符换成预览给出的文件摘要，再执行。输出路径必须是新文件，扩展名与输入一致。

```sh
python3 roster.py apply local/changes.csv local/base.dat local/new.dat --sha256 SOURCE_SHA256 --plan-sha256 PLAN_SHA256
python3 roster.py inspect local/new.dat 0 1
```

5. 对新文件再次执行 `preview`。同一张修改表应该产生空的 `changes` 列表。若要用于实机，请保留原文件并先在独立副本验证。自动测试采用合成数据。开发时也使用个人本地的 525 人整份名单副本核对了 42 个属性列，未测试其他版本。

**总评说明**　`overall_target` 是方便复测的目标数字。工具只写入 CSV 明列的属性。游戏可能对部分球员沿用既有总评，更新分项后仍需在游戏内核对。

## 批量检查面补 IFF

将有权使用的独立面补放到本地目录。命令接受多个文件或目录，只检查目录当前层的 `.iff` 文件，不写入任何文件。

```sh
python3 facecheck.py local/faces/
python3 facecheck.py --json local/first.iff local/second.iff
```

支持安卓双段 ZLIB 布局。检查文件标识、长度、偏移、压缩流完整性及解压长度。允许末段之外的全零填充，单个文件和单段解压上限均为 64 MiB。退出码 0 表示全部通过，1 表示有异常或目录为空。通过只说明容器和压缩流符合这套规则，模型兼容性、外观和分享权限仍需单独核实。

## 核对头像目录

```sh
python3 portraitcheck.py local/PORTRAIT.IFF local/PORTRAIT.CDF
python3 portraitcheck.py local/PORTRAIT.IFF local/PORTRAIT.CDF --csv local/portraits.csv
```

只读检查安卓 98.0.2 的 2,362 个目录键、元数据键、偏移、段长和 4,724 段 ZLIB 流，单段压缩与解压上限均为 16 MiB。可选 UTF-8 表格含 `portrait_id` 列，每人一行，填写游戏头像编号（0 至 65535）。其他列可保留。终端输出 JSON，`missing` 列出目录缺失的编号，`shared` 列出多人共用的编号，值为对应 CSV 行号。结构错误、表格异常或编号缺失时返回 1，仅有复用时返回 0。工具不会导出图像，也无法判断图像与球员是否相符。

## 参与维护

- [贡献流程](CONTRIBUTING.md)说明如何提交带出处的数字、原帖链接和兼容性报告。
- [社区与素材来源](docs/community.md)列出可参考的项目和授权范围。
- [MIT 许可](LICENSE)适用于本仓库的原创代码。仓库不附第三方游戏文件、球员名单、模型或贴图，也不代表游戏发行方。
