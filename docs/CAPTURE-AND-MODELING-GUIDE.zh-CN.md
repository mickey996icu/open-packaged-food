# 实拍裁图与数据建模实操指南（`opf` v0.3）

**[English](CAPTURE-AND-MODELING-GUIDE.md) | [简体中文](CAPTURE-AND-MODELING-GUIDE.zh-CN.md)** · **[返回贡献指南](../CONTRIBUTING.zh-CN.md)** · **[Agent Skill 规范](../skills/opf/SKILL.md)**

本指南面向 `opf-media` 与 `opf-data` 数据贡献者，汇总人工审稿的 **7 项准入红线**、**异形/紧凑包装裁图与打码方法**、**多法域建模与常见边界口径**，以及 **`validate` / `audit` 诊断排障表**。

---

## 一、人工审稿 7 项红线与放行边界对照表

自动化 CI（`validate`、`validate-media`、`check-media-refs`、`check-pr-meta`）仅检查语法、哈希与签名；每笔 PR 均会经过逐图人工核对，触发以下红线将退回修改：

| 序号 | 审稿红线（退回修改） | 合规放行边界（正常合入） |
| :--- | :--- | :--- |
| **1. 商业封面与隐私** | 含整盒/整袋正面商业主视觉封面大图、电商渲染图、人脸/手指、小票价格、或未遮挡的**精确到日**生产/到期喷码。 | 仅保留功能性文字区域；日级喷码已用纯色块遮住“日+批号”（可保留 `YYYY-MM` 年月），且无 EXIF/XMP 元数据。 |
| **2. 清晰度与边缘切字** | 对焦模糊、过度压缩马赛克，或**人为取景不全**切丢配料、数值、标准号、厂名关键字符。 | 关键文字肉眼清晰可读；**出厂物理热压封边/折边轻微吃掉边缘 `≤ 1/4` 字高**，只要剩余笔画可唯一无歧义辨识（且厂名/地址可与同图 `SC` 互证），正常放行。 |
| **3. `region` 名实相符** | 图内无条形码却标为 `barcode_net_content`，或将整面背标标为 `other`。 | 按下方 7 类标准 `region` 准确标注（无条码的纯净含量或局部品名文字块统一标 `other`）。 |
| **4. 100% 依图逐字** | 无实拍图却从电商标题盲填净含量/宣称，或擅自改写原表印刷数字、伪造全 `0` 营养表。 | 所有录入字段均可在同批裁剪图中逐字核对；背面无净含量且未拍正面角标时保持 `"net_content": []` 留空。 |
| **5. 关键字段零错漏** | 配料错别字、漏抄图中可见致敏原/`SC`/产品标准号，或把公司商事注册号/税号填入 `parties[].license`。 | 配料、致敏原、标准号、主体信息与图面完全一致；商事注册号（SSM/UEN/CNPJ）保留在 `parties[].name` 内。 |
| **6. 进口贴标与条码** | 原装外文标与进口合规加贴纸混拼（如拿贴纸中文名拼原标外文营养表），或有 GTIN 条码却用合成 `opf:` ID。 | 进口加贴标独立建对应市场轨道（如 `HK/default` + `HK/CFS-132W`）并全套采用贴纸文字与营养表；仅外包装确无 GTIN 时才用 `opf:` ID。 |
| **7. 实拍照片佐证** | 外部 PR 提交纯文字 `community_report`（无 `label_photo`）却填报 `GB28050-2025`、营销宣称、包材码或存在逻辑冲突。 | 外部社区贡献附带实拍裁剪 WebP（`label_photo`）；维护者冷启动无图整理仅收录纯客观事实（禁传网图、禁录营销 `claims_text`、不填 `vintage_month`/`packaging_code` 且通过能量平衡验算）。 |

---

## 二、7 类 `region` 选型与特殊包装裁图规范

### 1. 标准 `region` 选型表

| `region` 枚举值 | 适用画面内容 | 常见误区提醒 |
| :--- | :--- | :--- |
| `nutrition_table` | 独立裁剪的营养成分表（含表头基准、数值、NRV%/%DV 及表底修约脚注） | 若同框包含完整配料表，优先分裁或改标 `full_back_label`。 |
| `ingredients_box` | 配料表/原料表文字框（可连带紧邻的致敏原提示行） | 勿切漏末尾添加剂或定量百分比说明。 |
| `allergen_statement` | 独立排版的致敏原声明框（如 `含有：...`、`ALÉRGICOS: CONTÉM...`） | 若已完整包含在 `ingredients_box` 图内，无需重复单裁。 |
| `manufacturer_block` | 委托方/生产商名称、厂址、产地、产品标准代号、`SC` 许可证、保质期与贮存条件 | 印有日级喷码时，按下方规则遮挡“日+流水批号”。 |
| `barcode_net_content` | **必须包含条形码**（可同框带净含量文字） | **严禁**将不含条码的纯“净含量：227g”文字块标为此项（应标 `other`）。 |
| `full_back_label` | 单面集中排版的信息面整面裁图（同时含配料、营养表、厂家/条码等纯文字版面） | 若中央含商业主图（如环形酸奶盖），须先用纯色块遮死中央商业插画后再标此项。 |
| `other` | 正面边角紧贴文字裁出的极小块**品名/品牌**或**无条码净含量**局部文字条、特征指标表、高糖警示标（如巴西 `ALTO EM` 放大镜标） | 严禁把整张包装正面大图塞入 `other`。 |

### 2. 三类特殊实拍场景标准处理法

1. **环形紧凑盖面 / 单面文字环绕主图（如杯装酸奶铝箔盖、小果冻盖）**：
   - **推荐做法**：整面垂直拍清盖面，沿盖缘裁出完整文字外圈，再用**纯白或中性灰不透明纯色块**将正中央纯商业插画/产品渲染图彻底遮盖（**严禁触碰外圈任何合规文字笔画**），标记 `region: "full_back_label"`。
   - **不建议做法**：无需切碎成 3–4 段弯曲窄条（易破坏弧形行文连贯性并触发低分辨率窄条告警 `LOW_RES_BLURRY_CROP`）。
2. **侧面/背面缺品名品牌或净含量，仅印在正面美食大图边角（如黄油块、进口巧克力）**：
   - **品名与品牌（必填）**：侧面正常裁取配料、营养表、条码与厂家；若侧面**完全未印**品牌或法定品名，从正面**紧贴品牌/品名文字外缘 4–8px** 单独裁出极小块局部文字条（不含完整美食摆盘主构图），标记 `region: "other"`。
   - **净含量（可选）**：可在正面紧贴 `净含量 227g` 文字外缘单裁极小块局部文字条（标 `region: "other"`）；若未拍正面且侧面无法推算净含量，直接将 `core.net_content` 设为空数组 `[]` 且省略 `attributes.net_content_label` 即可（系统保留精确每 `100g`/`100ml` 数据，仅省略整包 `per_unit` 换算）。
3. **日级喷码脱敏（“留月去日”纯色遮罩法）**：
   - 包装上的打印喷码若为 `2026/08/15 14:22 F2`，用纯白/纯黑矩形块仅遮盖 `/15 14:22 F2`，保留 `2026/08` 可见并在 `evidence[].vintage_month` 填入 `"2026-08"`；若年月与日粘连无法单遮，可整行喷码全部纯色遮死并省略 `vintage_month`。

---

## 三、高频数据建模与疑难场景标准口径

### 1. 法域 `regulatory_profile` 速查与选型

切勿盲目照搬最小模板中的 `CN/GB28050-2011`：

- **中国大陆（`CN`）**：
  - 营养表为 **1+6 必填项**（同时标示**饱和脂肪**与**糖**）或印有 **`儿童青少年应避免过量摄入盐油糖`** $\rightarrow$ 必须选 **`"CN/GB28050-2025"`**（注意：GB 28050-2025 表 1 规定总脂肪 0 界限值为 `≤ 0.5g/100g`，而**饱和脂肪 0 界限值为 `≤ 0.1g/100g`**）；
  - 传统 **1+4 营养表**（能量、蛋白质、脂肪、碳水化合物、钠）$\rightarrow$ 选 **`"CN/GB28050-2011"`**。
- **中国香港（`HK/CFS-132W`）**：`track: "HK/default"`，1+7 营养表（含饱和脂肪、反式脂肪、糖），常见进口商繁/英合规加贴标。
- **新加坡（`SG/SFA-FR`）** / **马来西亚（`MY/MOH-R18B`）**：分别对应 `SG/default` 与 `MY/default`（大马为 1+5 必填含总糖，常见马来文 `Ramuan:`）。
- **韩国（`KR/MFDS-2024`）**：`track: "KR/default"`，9 大强制营养素（含胆固醇、反式脂肪 `<0.2g` 零界限）及韩国法定致敏原（含猪肉、牛肉、鸡肉、桃、番茄等）。
- **巴西（`BR/ANVISA-429`）**：`track: "BR/default"`，葡语 `pt` 标签，强制百克列含总糖（`sugars_total`）、添加糖（`sugars_added`）、膳食纤维，支持简化声明脚注与正面 `ALTO EM ...` 警示语。
- **澳大利亚与新西兰（`AU/FSANZ-1.2.8`）**：`track: "AU/default"` 或 `"NZ/default"`，双栏表优先抄录精度更高的 `Per 100g`/`100mL` 列并同步填写 `core.serving_size`。
- **美国（`US/FDA-NLEA`）** / **日本（`JP/CAA-2015`）** / **欧盟与英国（`EU/1169-2011`）**：按印刷原文语种与基准如实录入（按份标示时务必填写 `core.serving_size`）。

### 2. 国标/国际“0 界限值”修约导致的 `子项 > 总项`（原样照录，勿改数字）

- **典型场景**：某执行 `CN/GB28050-2025` 的软糖因每 100g 总脂肪 `≤ 0.5g`（法定可修约标 `0`），厂方原表真实印刷为 **`脂肪: 0 g`**，但下一行饱和脂肪（0 界限为 `≤ 0.1g`）按实测标为 **`—饱和脂肪: 0.2 g`**，表面出现 `0.2g > 0g`。
- **标准做法**：
  1. **严格按包装原表字面抄录** `"fat_total": "0"` 与 `"fat_saturated": "0.2"`，**严禁**把 `0` 擅自改成 `0.5`、加 `<` 号或漏抄饱和脂肪；
  2. 无需额外自定义字段：`opf normalize` 会自动将标 `0` 的总脂肪编译为 `{"qualifier": "<", "value": "0.5", "unit": "g", "basis": "regulatory_upper_bound"}` 并附带 `REGULATORY_ZERO_ROUNDING_ARTIFACT` 质量标记；
  3. 在 `opf audit`（`v0.3.6+`）中，凡总项标 `0` 且子项处于该法域总项 0 界限上界以内者，仅输出 `INFO` 提示（`SUBSET_WITHIN_ZERO_THRESHOLD`），**不会触发 `ERROR` 或 `--strict` 阻断**。若非零总项与子项因修约间隔不同出现 `≤ 0.5g` 尾差（如总碳水整数修约 `4g`、糖小数修约 `4.2g`），系统会输出 `WARN`（`NUTRIENT_SUBSET_ROUNDING_GAP`）供审稿看图复核。

### 3. 复杂配料括号与原袋物理漏印闭合括号（最小补齐规则）

1. **词中括号带词尾后缀 & 多层夹心括号（`v0.3.6+` 原生支持）**：
   - 词中括号后紧跟词根尾缀（如 `番茄丁(块)罐头`、`浓缩苹果(梨)汁`、韩语 `돼지고기(국산)추출물`）：`opf parse-ingredients` 会自动保留完整原子名称 `"番茄丁(块)罐头"`（若其后再跟 `(≥15%)` 或展开配料括号亦自动拆分）；
   - 多组定性/定量/展开夹心括号（如 `黑松露菌酱(复合调味酱)(≥3%)(双孢蘑菇、水)` 或 `黑松露菌酱(复合调味酱)(双孢蘑菇、水)(≥3%)`）：直接运行 `opf parse-ingredients` 即可无损通过 `verify_ingredients_round_trip`；若希望将定性与定量括号合并进父节点 `qualifier`，用分号连接即可（如 `"qualifier": "复合调味酱；≥3%"`），校验器支持跨 `children` 前中后分段单调对齐。
2. **原袋物理印刷漏印闭合括号（如厂方漏印末尾 `)` 或 `）`）**：
   - **标准做法**：校验器保持严格括号配对检查；请在 `attributes.ingredients_text` 对应缺失位置**仅补齐最小配对闭合括号**（与该处左括号全/半角一致），**严禁增删或改动任何配料文字与数字**，并在提交时的 `--reason`（`revisions[].reason`）或 PR 描述中注明：`原袋印刷漏印闭合括号，已按原义补齐最小配对括号`。

### 4. 法定免标营养表、特征指标与 `parties[].license` 边界

- **法定豁免营养表**（参考模板 [`draft.exempt-water.json`](../skills/opf/examples/draft.exempt-water.json)）：包装确未印营养表时，设 `"nutrition_declared": null` 并填写 `"nutrition_exemption": {"category": "...", "legal_basis": "..."}`。定量特征指标（如天然水矿物质范围、无量纲 `pH`、茶多酚、固形物含量）统一写入 **`core.special_indicators`**，质量等级写入 **`attributes.quality_grade`**。
- **`parties[].license` 仅填食品监管证照**：仅录入中国 `SC`（`SC` + 14 位数字）、海关总署在华注册号（如 `CSKOR...`）、韩国品目制造报告号等食品安全/卫生许可。马来西亚 SSM（`1415058-W`）、新加坡 UEN、巴西 CNPJ（`XX.XXX.XXX/XXXX-XX`）等公司商事或税务登记号，一律随原文保留在 `parties[].name` 中，将 `license` 留空。

### 5. 标准化连锁现制餐品与现制茶饮官方营养公示（`*-MENU`）

- **准入红线**：仅限品牌官方已公开发布定量营养数据的标准化连锁现制单品（如麦当劳、肯德基、星巴克、瑞幸、喜茶、霸王茶姬等，参考模板 [`draft.chain-menu.json`](../skills/opf/examples/draft.chain-menu.json)）；**严禁**收录无官方定量营养公示的菜肴或第三方菜谱估算值。
- **命名、规格粒度与 Profile**：使用 `opf:<brand>/<item>/<spec>`，优先仅收录官方标准基准代表规格（如 `regular`、`medium`、`standard-ice-no-sugar`），避免小料/冰度排列组合爆炸；按法域选用 `"CN/NHC-MENU"`、`"US/FDA-MENU"` 或 `"INTL/CHAIN-MENU"`（用 `INTL/CHAIN-MENU` 时须显式指定两位国家/地区市场 `track`，如 `"HK/default"`、`"SG/default"`）。
- **无克重单份 vs. 有杯量单品**：官方未公布克重/容量时，设 `"net_content": []` 且省略 `core.serving_size`，填 `"basis": {"value": "1", "unit": "serving"}`（自动编译为 `normalized.basis: "1serving"`，不混入百克营养筛选）；官方公布杯量/克重（如 `470ml`）时填入 `core.serving_size`，系统自动同时编译 `100ml` 与整杯 `per_unit`。
- **配料、致敏原与来源标记**：官方未披露完整配料表时设 `"ingredients_text": []`；若官方发布致敏原表，如实填入 `core.allergens_declared` 与 `attributes.allergens_raw_text`；禁填营销 `claims_text`；未经品牌方书面授权时 `provenance` 必须标 `"maintainer"`（严禁伪标 `"brand_owner"`）。

---

## 四、常见校验与审计诊断码速查表

| 诊断码 / 报错关键词 | 级别 | 原因与解决办法 |
| :--- | :--- | :--- |
| `Unclosed bracket` / `Unbalanced closing bracket` | `validate` 阻断 | `ingredients_text` 括号未配对：先核对是否漏抄；若属原袋物理印刷漏印，在缺失处补齐最小配对括号并在 `reason`/PR 注明。 |
| `Ingredient round-trip check failed: uncaptured text` | `validate` 阻断 | 手写 `core.ingredients_tree` 漏掉了原文中的某段修饰词或子节点：运行 `./open-packaged-food/bin/opf parse-ingredients --lang <lang> --profile <profile> "<原文>"` 生成标准树。 |
| `SUBSET_WITHIN_ZERO_THRESHOLD` | `audit INFO` | 总项标 `0`、子项在法定 0 界限内（如 `脂肪 0g`、`饱和脂肪 0.2g`）：属合规修约现象，核对与原图一致即可直接提交。 |
| `NUTRIENT_SUBSET_ROUNDING_GAP` | `audit WARN` | 非零总项与子项存在 `≤ 0.5g` 修约尾差：确认未抄错行或小数点，在 PR 描述注明“原表修约如此”供审稿看图放行。 |
| `NUTRIENT_SUBSET_EXCEEDS_TOTAL` | `audit ERROR` | 子项超出总项且超出零界限/修约容差：通常为抄错小数点、串行或把 `mg`/`g` 填混，请对照原图修正。 |
| `COMPANY_REG_IN_FOOD_LICENSE` | `audit WARN` | 将境外公司注册号/税号填入了 `parties[].license`：移回 `parties[].name` 并清空 `license`。 |
| `DECLARED_ALLERGEN_UNMATCHED_IN_INGREDIENTS` | `audit WARN` | `allergens_declared.contains` 中的致敏原既不在配料树也不在 `allergens_raw_text`“含有”段：检查是否把“可能含有/共线生产”误填入 `contains`（应填 `may_contain`），或补全 `attributes.allergens_raw_text` 原文。 |
| `PR_META_ERROR: ... companion opf-media PR URL` | CI 阻断 | 数据 PR 引用了尚未合入 `opf-media/main` 的新图片但 PR 正文未贴真实的 `opf-media` PR 链接，或残留了 `<MEDIA_PR_URL>` 占位符：先开 `opf-media` PR 拿到真实链接后再填入 `opf-data` PR 正文。 |
