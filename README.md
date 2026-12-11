# InVEST Ecosystem Services Toolbox for ArcGIS Pro (`InVEST-ArcGIS-Pro-Toolbox`)

基于 [natcap/invest](https://github.com/natcap/invest)（`natcap.invest 3.21.0`）打造的**零硬编码路径、可整包迁移、适配任意版本 ArcGIS Pro（2.x – 3.7+）** 的独立 Python 工具箱。无需安装 InVEST 桌面客户端，即可在 ArcGIS Pro 中直接完成全部 26 个模型和 8 个实用工具的参数配置、条件联动、官方校验、运行、HTML 报告及批处理。

---

## 一、GitHub 快速开始 (Quick Start)

1. 克隆本仓库或下载 ZIP 并解压到本地任意目录（支持中文与空格路径）：
   ```bash
   git clone https://github.com/JackLoveced/InVEST-ArcGIS-Pro-Toolbox.git
   ```
2. 双击运行 **`一键初始化环境.bat`**（自动通过 Windows 注册表定位 ArcGIS Pro 内置 conda 或本机 Anaconda/Miniconda，创建独立的 `_invest_env` 运行环境；不修改 ArcGIS Pro 自带的 `arcgispro-py3`）。
3. 双击 **`一键自检与诊断.bat`** 确认本机 ArcGIS Pro 与 `_invest_env` 正常。
4. 打开 **ArcGIS Pro** -> **目录 (Catalog)** -> 右键 **工具箱 (Toolboxes)** -> **添加工具箱 (Add Toolbox)** -> 选择 `InVEST_Pro.pyt` 即可使用。

---

## 二、两种电脑间迁移方式

本工具箱无任何硬编码路径（`invest_config.json` 默认 `"python_exe": "auto"`，自动按相对路径定位）：

### 方式 A：离线零配置便携迁移（支持无网电脑）
1. 在已初始化环境的电脑上，双击 **`打包迁移工具.bat`** 选 `[1] 完整离线便携包` 生成 `InVEST_Pro_Portable_Full.zip`（或直接拷贝含 `_invest_env` 的整个文件夹）到目标电脑任意目录。
2. 双击 **`一键自检与诊断.bat`** 确认通过后，在目标电脑 ArcGIS Pro 中添加 `InVEST_Pro.pyt` 即可直接运行。

### 方式 B：轻量源码迁移（适合网络传输 / Git 分发）
1. 双击 **`打包迁移工具.bat`** 选 `[2] 轻量源码包`（仅打包源码与清单，不含 `_invest_env`，体积约 0.25 MB），拷贝到目标电脑解压。
2. 在目标电脑双击 **`一键初始化环境.bat`** 创建 `_invest_env`（如需更小体积可传参 `--openblas`）。
3. 在 ArcGIS Pro 中添加 `InVEST_Pro.pyt` 即可使用。

---

## 三、跨版本 ArcGIS Pro 兼容设计

为确保在 **ArcGIS Pro 2.x（Python 3.6–3.8）** 到 **ArcGIS Pro 3.x（Python 3.9–3.13+）** 均能稳定运行：
1. **隔离运算内核**：全部 `natcap.invest` 运算及 C++/GDAL 扩展运行于自带的 `_invest_env`（Python 3.12 + GDAL 3.13.3 + VC++ 运行库），**绝不修改目标电脑的 `arcgispro-py3`**，避免不同版本 ArcGIS Pro 自带 `gdal_e.dll` 差异带来的冲突。
2. **Pro 2.x / 3.x UI 与地理处理 API 兼容**：
   - `invest_toolkit` 全部采用兼容 Python 3.6+ 的语法（无 `:=`、`match/case` 或 `subprocess(..., text=True)`）。
   - 所有参数 `category` 在 `arcpy.Parameter(...)` 构造后赋值；向量桥接优先采用通用 `CreateSQLiteDatabase` + `CopyFeatures` 写入 GeoPackage，并在老版本失败时自动回退至 `FeatureClassToFeatureClass` 输出 Shapefile。
   - 所有 `DEFolder` 工作空间参数使用 `direction="Input"` 并在 `updateMessages` 中清除 `000732` / `000725` / `000258` 错误，无论目录是否预先存在均可正常执行。
3. **注册表自适应与非 ASCII 路径兜底**：
   - 自动读取 `HKCU/HKLM\SOFTWARE\ESRI\ArcGISPro` 注册表检测任意盘符下的 ArcGIS Pro 安装路径与版本。
   - 运行时动态绑定 `GDAL_DATA` 与 `PROJ_DATA` 到当前 `_invest_env` 位置，并在遇到中文/特殊字符路径时自动回退 Windows 8.3 短路径以保障 `proj.db` 正常查询。

---

## 四、工具箱内容概览

- **00. 环境与配置**：`EnvSetupTool`（环境诊断/修复/语言设置/GeoMetaMaker 配置）、`SyncModelsTool`（刷新模型与插件清单）
- **01. 陆地生态系统模型（8 个）**：`Carbon`、`ForestCarbonEdgeEffect`、`HabitatQuality`、`HabitatRiskAssessment`、`Pollination`、`CropProductionPercentile`、`CropProductionRegression`、`ScenicQuality`
- **02. 淡水生态系统模型（5 个）**：`AnnualWaterYield`、`NutrientDeliveryRatio`、`SedimentDeliveryRatio`、`SeasonalWaterYield`、`UrbanFloodRiskMitigation`
- **03. 海洋与海岸带模型（5 个）**：`CoastalBlueCarbon`、`CoastalBlueCarbonPreprocessor`、`CoastalVulnerability`、`WaveEnergy`、`WindEnergy`
- **04. 城市与游憩模型（5 个）**：`UrbanCoolingModel`、`UrbanNatureAccess`、`Stormwater`、`UrbanMentalHealth`、`Recreation`
- **05. 辅助空间工具（3 个）**：`DelineateIt`、`RouteDem`、`ScenarioGeneratorProximity`
- **06. 参数集、脚本导出与批处理（6 个）**：`RunDatastackTool`、`ValidateDatastackTool`、`BuildDatastackArchiveTool`、`ExportPythonScriptTool`、`BatchRunTool`、`InspectModelSpecTool`

---

## 五、一键批处理脚本说明

| 脚本文件 | 用途 |
| --- | --- |
| `一键自检与诊断.bat` | 自动检测目标电脑 ArcGIS Pro、`_invest_env`、GDAL/PROJ 与 C++ 扩展并尝试 `arcpy.ImportToolbox` |
| `一键初始化环境.bat` | 在缺失 `_invest_env` 的电脑上自动联网安装并生成清单与 XML |
| `打包迁移工具.bat` | 生成“完整离线便携包”或“轻量源码包” ZIP 文件 |

---

## 六、开源许可

本项目采用 [Apache-2.0 License](LICENSE) 开源许可（与上游 [natcap/invest](https://github.com/natcap/invest) 一致）。
