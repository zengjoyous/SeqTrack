// Builds docs/slides.pptx (editable) for the SeqTrack defence.
// PDF: python scripts/render_slides.py (converts this deck with LibreOffice).
const path = require("path");
const pptxgen = require("pptxgenjs");

const ROOT = path.resolve(__dirname, "..");
const ASSET = (name) => path.join(ROOT, "docs", "assets", "report", name);
const OUT = path.join(ROOT, "docs", "slides.pptx");

const THEME = {
  name: "SeqTrack",
  headFontFace: "Noto Sans CJK SC",
  bodyFontFace: "Noto Sans CJK SC",
  colors: {
    dk1: "172A32", lt1: "FFFFFF", dk2: "123B3A", lt2: "F3F7F5",
    accent1: "0F766E", accent2: "D97706", accent3: "DDF0EB", accent4: "FFF0D8",
    accent5: "5D6D73", accent6: "B9C8C8", hlink: "0F766E", folHlink: "123B3A",
  },
};
const HEX = { teal: "0F766E", dark: "123B3A", ink: "172A32", muted: "5D6D73", orange: "D97706", pale: "DDF0EB", warm: "FFF0D8", line: "B9C8C8", paper: "F3F7F5" };

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = "曾静怡，郑诗霏";
pres.title = "SeqTrack P08 答辩";
const C = pres.SchemeColor;

pres.defineSlideMaster({
  title: "Cover",
  background: { color: HEX.dark },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 2.0, w: 11.5, h: 1.4, fontSize: 40, bold: true, color: C.background1, valign: "bottom", align: "left" }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.9, y: 3.55, w: 11.5, h: 2.4, fontSize: 18, color: C.accent3, valign: "top" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Content",
  background: { color: HEX.paper },
  margin: [0.4, 0.6, 0.5, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.8, fontSize: 28, bold: true, color: C.text2, valign: "middle", align: "left" }, text: "" } },
  ],
  slideNumber: { x: 12.3, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: HEX.muted, align: "right" },
});

let n = 0;
const slide = (master, section) => { n += 1; return pres.addSlide({ masterName: master, sectionTitle: section }); };
const text = (s, t, o) => s.addText(t, { isTextBox: true, fontSize: 15, color: C.text1, valign: "top", margin: 0, objectName: o.name || `text${n}`, ...o });
const bullets = (items, size = 15) => items.map((t, i) => ({ text: t, options: { bullet: { indent: 16 }, fontSize: size, paraSpaceAfter: size >= 17 ? 14 : 8, breakLine: i < items.length - 1 } }));
const card = (s, x, y, w, h, fill, name) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill }, line: { color: fill }, objectName: name });
const heading = (s, x, y, w, t, color = C.accent1) => text(s, t, { x, y, w, h: 0.4, fontSize: 17, bold: true, color, name: `heading-${t}` });
const image = (s, file, x, y, w, ratio, alt) => s.addImage({ path: ASSET(file), x, y, w, h: w * ratio, altText: alt, objectName: file });
const note = (s, t) => s.addNotes(t);

// 1 Cover
pres.addSection({ title: "开场" });
let s = slide("Cover", "开场");
s.addText("从一条结果，追回整条证据链", { placeholder: "title" });
s.addText([
  { text: "SeqTrack：测序样本与分析结果追踪系统", options: { fontSize: 22, bold: true, breakLine: true } },
  { text: "BIO3514 数据库原理课程项目 P08", options: { fontSize: 16, breakLine: true } },
  { text: " ", options: { fontSize: 10, breakLine: true } },
  { text: "曾静怡　524080910053　　郑诗霏　524031910063", options: { fontSize: 16, breakLine: true } },
  { text: "2026-12-16", options: { fontSize: 14 } },
], { placeholder: "body" });
note(s, "一句话介绍：小型生物信息学实验室的样本、测序和分析结果追踪系统，重点是每份结果都能追溯来历。");

// 2 Problem
pres.addSection({ title: "问题与数据" });
s = slide("Content", "问题与数据");
s.addText("一份结果，要能说清它的来历", { placeholder: "title" });
card(s, 0.6, 1.4, 5.9, 3.9, HEX.lt1 || "FFFFFF", "card-questions");
heading(s, 0.9, 1.6, 5.4, "系统回答的问题");
text(s, bullets(["这个结果来自哪个样本、哪些输入文件？", "用了哪个流程版本、什么参数？", "失败过几次，怎样重跑，谁审核的？", "我能看到哪些项目，能做哪些操作？"], 18), { x: 0.9, y: 2.15, w: 5.4, h: 3.0 });
card(s, 6.8, 1.4, 5.9, 3.9, "FFFFFF", "card-contents");
heading(s, 7.1, 1.6, 5.4, "系统里有什么");
text(s, bullets(["ENA 固定快照：3 个研究、36 个样本、48 条测序记录", "7 人虚构实验室，5 种角色分工", "上传 9 类测序格式，服务器检查内容后保存", "3 个内置流程在服务器上真实运行"], 18), { x: 7.1, y: 2.15, w: 5.4, h: 3.0 });
card(s, 0.6, 5.6, 12.1, 1.15, HEX.pale, "card-origins");
text(s, [
  { text: "每条记录都标明来源　", options: { bold: true, color: C.text2 } },
  { text: "public_ena · teaching_simulation · local_upload · builtin_pipeline · lab_project", options: { fontFace: "Noto Sans Mono CJK SC", fontSize: 14 } },
], { x: 0.9, y: 5.6, w: 11.6, h: 1.15, valign: "middle", name: "origins" });
note(s, "真实数据只有 ENA 元数据；分析运行是教学模拟或内置流程在合成样例上的真实计算，来源字段把它们区分开。");

// 3 ER
pres.addSection({ title: "数据库设计" });
s = slide("Content", "数据库设计");
s.addText("生命周期不同的事物，分开存", { placeholder: "title" });
image(s, "er_core.png", 0.6, 1.3, 8.2, 1288 / 2400, "核心 ER 图");
const stats = [["18", "张表"], ["2", "个视图"], ["28", "个外键"], ["7", "次迁移"]];
stats.forEach(([v, l], i) => {
  const y = 1.35 + i * 1.0;
  text(s, v, { x: 9.2, y, w: 1.3, h: 0.8, fontSize: 36, bold: true, color: C.accent1, valign: "middle", name: `stat-${l}` });
  text(s, l, { x: 10.5, y, w: 2.2, h: 0.8, fontSize: 16, color: C.text1, valign: "middle", name: `stat-label-${l}` });
});
text(s, "analysis_run(project_id, sample_id) 复合外键保证样本属于项目；FASTQ 通过 sequencing_run_id 指回测序。三张核心表做了 FD 与 3NF 分析，唯一冗余 sample.qc_status 由触发器保证与最新测量一致。", { x: 0.6, y: 5.95, w: 12.1, h: 1.0, fontSize: 13, color: C.accent5 });

// 4 Rules
s = slide("Content", "数据库设计");
s.addText("规则写在数据库里，而不只在页面上", { placeholder: "title" });
card(s, 0.6, 1.4, 6.6, 5.2, "FFFFFF", "card-rules");
heading(s, 0.9, 1.6, 6.0, "约束与触发器");
text(s, bullets(["状态只能 created → running → succeeded / failed", "成功前，流程定义里的必需输出必须齐全", "输出用途必须是流程定义列出的", "状态事件只增不改，已用流程版本不能修改", "每次失败只能重试一次，重试链是一条直线", "当前质控判定必须等于最新一次测量"], 17), { x: 0.9, y: 2.15, w: 6.1, h: 4.3 });
card(s, 7.5, 1.4, 5.2, 5.2, HEX.pale, "card-migrations");
heading(s, 7.8, 1.6, 4.6, "七次迁移演进", C.text2);
const migrations = [["001", "核心表、视图与触发器"], ["002–003", "约束补强与索引"], ["004", "上传、内置流程、实验室身份"], ["005", "系统角色与项目负责人"], ["006", "课题组长新建项目"], ["007", "测序外键、单次重试、输出用途"]];
s.addTable(migrations.map(([a, b]) => [{ text: a, options: { bold: true, color: HEX.teal } }, { text: b }]), { x: 7.8, y: 2.15, w: 4.7, colW: [1.2, 3.5], fontSize: 13, color: HEX.ink, border: { type: "none" }, rowH: 0.5, objectName: "migrations" });
text(s, "迁移只增字段、约束和索引，可在有数据的库上直接执行。", { x: 7.8, y: 5.4, w: 4.7, h: 0.9, fontSize: 12, color: C.accent5 });

// 5 Provenance
pres.addSection({ title: "事务与追溯" });
s = slide("Content", "事务与追溯");
s.addText("一条结果怎样追回样本与流程", { placeholder: "title" });
image(s, "provenance.png", 0.6, 1.6, 12.1, 430 / 2400, "来源链示意图");
card(s, 0.6, 4.2, 12.1, 2.3, "FFFFFF", "card-q06");
heading(s, 0.9, 4.4, 11.5, "Q06 实测返回");
text(s, "输出 #61 → 运行 #1 → variant-call 1.1.0 → 输入 #37 → SAMD00026859", { x: 0.9, y: 4.95, w: 11.5, h: 0.6, fontSize: 20, bold: true, color: C.text2, name: "q06-chain" });
text(s, "来源链在一个只读的可重复读事务里读取，各部分来自同一时刻的快照；每一步都对应一个外键。", { x: 0.9, y: 5.65, w: 11.5, h: 0.7, fontSize: 14, color: C.accent5 });

// 6 Transaction
s = slide("Content", "事务与追溯");
s.addText("完成运行是一个事务", { placeholder: "title" });
const steps = ["SELECT … FOR UPDATE 锁定运行", "检查状态为 running，用途符合流程定义", "核对暂存文件，计算大小和 SHA-256", "写文件、样本关联、输出关系", "改为 succeeded 并追加状态事件"];
steps.forEach((t, i) => {
  const y = 1.45 + i * 0.78;
  s.addShape(pres.shapes.OVAL, { x: 0.6, y: y + 0.05, w: 0.5, h: 0.5, fill: { color: HEX.teal }, line: { color: HEX.teal }, objectName: `step-dot-${i + 1}` });
  text(s, String(i + 1), { x: 0.6, y: y + 0.05, w: 0.5, h: 0.5, fontSize: 15, bold: true, color: C.background1, align: "center", valign: "middle", name: `step-num-${i + 1}` });
  text(s, t, { x: 1.3, y, w: 5.4, h: 0.6, fontSize: 15, valign: "middle", name: `step-${i + 1}` });
});
text(s, bullets(["缺少必需输出：400，运行保持 running", "用途不在流程定义中：400", "第二个输出地址冲突：409，第一个也一起回滚", "路径含 ../：400"], 14), { x: 0.6, y: 5.5, w: 6.1, h: 1.6, color: C.accent5 });
card(s, 7.2, 1.45, 5.5, 5.3, HEX.dark, "card-concurrency");
text(s, [{ text: "200", options: { color: "5EEAD4" } }, { text: "  +  ", options: { color: HEX.line, fontSize: 30 } }, { text: "409", options: { color: "FBBF24" } }], { x: 7.4, y: 1.8, w: 5.1, h: 1.3, fontSize: 54, bold: true, align: "center", valign: "middle", name: "concurrency-codes" });
text(s, "两个线程同时完成同一次运行", { x: 7.5, y: 3.2, w: 4.9, h: 0.5, fontSize: 16, bold: true, color: C.background1, align: "center", name: "concurrency-title" });
text(s, "行锁让后到的请求看到已提交的状态。库里只有 1 条输出关系、1 条成功事件。", { x: 7.6, y: 3.9, w: 4.7, h: 1.4, fontSize: 14, color: C.accent3, align: "center", name: "concurrency-body" });
text(s, "保证来自行锁、状态检查和约束，不靠前端禁用按钮。", { x: 7.6, y: 5.5, w: 4.7, h: 1.0, fontSize: 13, color: C.accent6, align: "center", name: "concurrency-note" });

// 7 Retry
s = slide("Content", "事务与追溯");
s.addText("失败与重试：历史不被覆盖", { placeholder: "title" });
image(s, "state_machine.png", 1.0, 1.3, 11.3, 763 / 2400, "运行状态机");
card(s, 0.6, 5.05, 5.9, 1.75, "FFFFFF", "card-parent");
heading(s, 0.9, 5.2, 5.4, "原运行保留");
text(s, "失败状态、原因和事件都不变；同一次失败第二次重试返回 409。", { x: 0.9, y: 5.7, w: 5.4, h: 1.0, fontSize: 14 });
card(s, 6.8, 5.05, 5.9, 1.75, "FFFFFF", "card-child");
heading(s, 7.1, 5.2, 5.4, "重试是一次新运行");
text(s, "复制样本、流程、参数和输入，名称自动编号 -R1、-R2；Q07 用递归查询还原整条链。", { x: 7.1, y: 5.7, w: 5.4, h: 1.0, fontSize: 14 });

// 8 Permissions
pres.addSection({ title: "权限与接口" });
s = slide("Content", "权限与接口");
s.addText("两层权限：系统角色 + 项目角色", { placeholder: "title" });
const roles = [["管理员", "建账号、停用、重置密码"], ["课题组长", "新建项目，自动成为负责人"], ["负责人", "管理本项目成员"], ["维护者", "登记质控、运行、上传、审核"], ["查看者", "只读和受控下载"]];
s.addTable([[{ text: "角色", options: { bold: true, color: "FFFFFF", fill: { color: HEX.teal } } }, { text: "能做什么", options: { bold: true, color: "FFFFFF", fill: { color: HEX.teal } } }],
  ...roles.map(([a, b]) => [{ text: a, options: { bold: true } }, { text: b }])],
  { x: 0.6, y: 1.45, w: 6.2, colW: [1.6, 4.6], fontSize: 14, color: HEX.ink, fill: { color: "FFFFFF" }, border: { type: "solid", pt: 0.75, color: HEX.line }, rowH: 0.62, valign: "middle", objectName: "roles" });
card(s, 7.1, 1.45, 5.6, 4.4, "FFFFFF", "card-enforcement");
heading(s, 7.4, 1.65, 5.0, "后端与数据库各守一层");
text(s, bullets(["每个接口按项目成员关系检查，跨项目访问 403", "后端只用受限账户 seqtrack_app：只能向 11 张表插入，只能删除成员关系", "状态事件、质控测量、导入记录无法被改写", "参数化 SQL，下载按文件 ID 鉴权"], 14), { x: 7.4, y: 2.2, w: 5.1, h: 3.5 });
text(s, "按钮会按角色隐藏，真正的权限检查在后端和数据库。", { x: 0.6, y: 6.2, w: 12.1, h: 0.5, fontSize: 16, bold: true, color: C.accent2, align: "center", name: "permission-note" });

// 9 Architecture
s = slide("Content", "权限与接口");
s.addText("45 个接口，前后端分离部署", { placeholder: "title" });
image(s, "architecture.png", 0.9, 1.3, 11.5, 850 / 2400, "系统架构");
card(s, 0.6, 5.5, 5.9, 1.45, "FFFFFF", "card-api");
text(s, [{ text: "Flask REST API　", options: { bold: true, color: C.accent1 } }, { text: "28 GET、14 POST、PUT/PATCH/DELETE 各 1；OpenAPI 为每个接口写明权限，44 个附真实示例。" }], { x: 0.85, y: 5.65, w: 5.45, h: 1.2, fontSize: 13, name: "api-text" });
card(s, 6.8, 5.5, 5.9, 1.45, "FFFFFF", "card-frontend");
text(s, [{ text: "React 双语前端　", options: { bold: true, color: C.accent1 } }, { text: "项目、样本、文件、运行、审核、上传、统计、成员与账号管理；手机电脑都可用，Nginx 同源反向代理。" }], { x: 7.05, y: 5.65, w: 5.45, h: 1.2, fontSize: 13, name: "frontend-text" });

// 10 Performance
pres.addSection({ title: "查询与验证" });
s = slide("Content", "查询与验证");
s.addText("查询与性能", { placeholder: "title" });
image(s, "execution_plans.png", 0.6, 1.35, 7.2, 700 / 2400, "执行计划");
text(s, "12 条业务 SQL：连接、分组、视图、递归、集合运算和一致性检查，Q08/Q09 异常 0 行；P01、P02 两组 EXPLAIN ANALYZE 各执行三次。", { x: 0.6, y: 3.65, w: 7.2, h: 1.2, fontSize: 14 });
card(s, 8.2, 1.35, 4.5, 5.5, HEX.dark, "card-scale");
text(s, "规模实验：40 万次运行", { x: 8.45, y: 1.55, w: 4.0, h: 0.5, fontSize: 16, bold: true, color: C.background1, name: "scale-title" });
text(s, "≈200×", { x: 8.45, y: 2.15, w: 4.0, h: 1.0, fontSize: 48, bold: true, color: "5EEAD4", name: "scale-number" });
text(s, "默认运行列表 0.013 ms，旧索引 2.626 ms", { x: 8.45, y: 3.2, w: 4.0, h: 0.7, fontSize: 14, color: C.accent3, name: "scale-runs" });
text(s, "状态时间线 0.004 ms，无索引 14.258 ms", { x: 8.45, y: 4.0, w: 4.0, h: 0.7, fontSize: 14, color: C.accent3, name: "scale-timeline" });
text(s, "实验发现旧索引与默认排序不一致，迁移 007 改为 (project_id, created_at DESC, analysis_run_id DESC)。", { x: 8.45, y: 4.9, w: 4.0, h: 1.7, fontSize: 12, color: C.accent6, name: "scale-note" });
text(s, "40 个项目、4 万样本、40 万运行与事件，均为合成数据，实验后整库删除。", { x: 0.6, y: 5.1, w: 7.2, h: 0.8, fontSize: 12, color: C.accent5 });

// 11 Tests
s = slide("Content", "查询与验证");
s.addText("测试与恢复", { placeholder: "title" });
const head = (t) => ({ text: t, options: { bold: true, color: "FFFFFF", fill: { color: HEX.teal } } });
const rows = [["后端 pytest", "141 passed", "约束、事务、并发、权限、上传、流程、案例库"], ["前端 Vitest", "16 passed", "格式化、中英词条、权限判断"], ["浏览器流程", "16 步", "按角色点击全流程，含手机宽度"], ["一键验收", "115 项", "Nginx 部署上 7 个账号、33 个测试文件"], ["备份恢复", "通过", "数据库与文件一起备份，隔离库恢复后逐表核对"], ["空库重建", "通过", "从迁移到演示数据可重复生成"]];
s.addTable([[head("检查"), head("结果"), head("内容")], ...rows.map(([a, b, c]) => [{ text: a, options: { bold: true } }, { text: b, options: { bold: true, color: HEX.teal } }, { text: c }])],
  { x: 0.6, y: 1.4, w: 12.1, colW: [2.4, 2.2, 7.5], fontSize: 14, color: HEX.ink, fill: { color: "FFFFFF" }, border: { type: "solid", pt: 0.75, color: HEX.line }, rowH: 0.56, valign: "middle", objectName: "tests" });
card(s, 0.6, 5.65, 12.1, 1.15, HEX.pale, "card-backup");
text(s, "备份 105,418 bytes；文件归档 41 个文件，36 个本地文件 SHA-256 全部吻合；文件检查无孤立或缺失文件。", { x: 0.9, y: 5.65, w: 11.6, h: 1.15, fontSize: 14, color: C.text2, valign: "middle", name: "backup" });

// 12 Limits, next steps, division
pres.addSection({ title: "总结" });
s = slide("Cover", "总结");
text(s, "局限与下一步", { x: 0.9, y: 0.8, w: 11.5, h: 1.0, fontSize: 36, bold: true, color: C.background1, name: "closing-title" });
text(s, [{ text: "局限", options: { bold: true, color: "FBBF24", fontSize: 20, breakLine: true, paraSpaceAfter: 10 } },
  ...bullets(["分析数据以教学模拟为主，内置流程输入是合成样例，数值没有生物学意义", "项目隔离由后端判断，未启用行级安全", "内置流程同步执行，适合 20 MiB 以内的文件", "本版检查在非容器部署上完成，Compose 镜像需本机重建验证"], 17)],
  { x: 0.9, y: 2.2, w: 6.0, h: 3.8, color: C.background1, name: "limits" });
text(s, [{ text: "下一步", options: { bold: true, color: "5EEAD4", fontSize: 20, breakLine: true, paraSpaceAfter: 10 } },
  ...bullets(["后台任务队列，接入 Snakemake / Nextflow", "PostgreSQL 行级安全", "外部流程输出自动登记"], 17)],
  { x: 7.3, y: 2.2, w: 5.2, h: 3.8, color: C.background1, name: "next" });
text(s, "郑诗霏：初版（Qoder 辅助）　｜　曾静怡：优化阶段（Claude 辅助）　｜　报告与演示两人共同核对", { x: 0.9, y: 6.55, w: 11.5, h: 0.5, fontSize: 13, color: C.accent6, name: "division" });

(async () => {
  await pres.writeFile({ fileName: OUT });
  const { applyTheme } = require("/mnt/skills/public/pptx/scripts/apply_theme.js");
  await applyTheme(OUT, THEME);
  console.log(`wrote ${OUT} (${n} slides)`);
})();
