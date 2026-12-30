#!/bin/zsh -f
# 用绝对路径找到脚本，同时保留命令行里相对路径的原意。
program="${0:A:h}/update.py"

run_update() {
    if [[ ! -f "$program" ]]; then
        print -u2 '找不到 update.py。请先完整解压工具包，保留原来的目录结构。'
        return 1
    fi
    local py fallback=''
    for py in "${commands[python3]:-}" /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        [[ -x "$py" ]] || continue
        "$py" -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1 || continue
        if (( $# == 0 )) && ! "$py" -B -c 'import tkinter' >/dev/null 2>&1; then
            fallback="$py"
            continue
        fi
        "$py" -B "$program" "$@"
        return $?
    done
    if [[ -n "$fallback" ]]; then
        print -u2 '当前 Python 缺少文件选择窗口。请按 docs/trades.md 的说明直接传入文件路径。'
    else
        print -u2 '请从 python.org 安装 Python 3.10 或更新版本，再打开此文件。'
    fi
    return 1
}

run_update "$@"
result=$?
if [[ -t 0 && -t 1 && $# -le 1 ]]; then
    print
    read -r '?按回车键结束。'
fi
exit "$result"
