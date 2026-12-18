## Windows（接收端 / 图形界面）

推荐使用 **Python 3.11（64 位）**

```powershell
cd D:\simulation\rm_serial_monitor
py -3.11 -m pip install -e ".[gui]"
```

如果需要使用 `decode --plot` 绘图功能，可以额外安装绘图和配置支持：

```powershell
py -3.11 -m pip install -e ".[gui,plot,config]"
```

也可以运行 `scripts\install.bat`。该脚本会在已安装 Python 3.11 时自动优先使用它。

### 仅安装核心功能（无 Qt / Python 3.12+）

如果只需要无图形界面的后端（`--server`）、协议解码或运行测试：

```powershell
py -3 -m pip install -e .
```

## Jetson / Linux（发送端 / 中转桥接）

Jetson 上无需安装图形界面所需的软件包。在仓库根目录执行：

```bash
chmod +x scripts/start_linux.sh
# 可选：以可编辑模式安装
python3 -m pip install --no-build-isolation --no-deps -e .
```

如果需要在 Linux/Jetson 上运行桌面图形界面，请安装：

```bash
sudo apt install python3-pyqt5 python3-pyqt5.qtwebengine python3-pyqtgraph python3-numpy
```
