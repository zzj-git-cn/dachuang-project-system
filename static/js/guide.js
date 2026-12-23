/* ==========================================================================
   页面上下文功能导览引擎（静态资源全自托管原生 JS）
   说明：
   1. 首次访问页面不自动弹出，仅在用户点击顶栏「? 帮助」按钮时手动打开
   2. 自动识别当前所在页面、用户角色与开放批次信息，提供分步高亮与本页速览
   3. 打开导览时给 .portal-shell 设置 inert 防止背景键盘穿透，自动避让核心数字区
   ========================================================================== */

(function () {
  'use strict';

  var body = document.body;
  if (!body || !body.dataset.uid) { return; }

  var role = body.dataset.role || 'student';
  var uname = body.dataset.uname || '同学';
  var endpoint = body.dataset.endpoint || 'index';
  var batchName = body.dataset.batchName || '';
  var batchEnd = body.dataset.batchEnd || '';
  var batchCap = body.dataset.batchCap || '';

  var helpBtn = document.getElementById('btn-page-help');
  var portalShell = document.querySelector('.portal-shell');

  function batchRuleText() {
    if (!batchName) {
      return '当前暂无开放接收新申报的批次，已立项项目仍可正常登记实施进度与经费。';
    }
    return '当前主开放批次「' + batchName + '」截止日期为 ' + batchEnd + '，单项资助上限 ' + batchCap + '。';
  }

  function getNavSafeTop() {
    var nav = document.getElementById('floating-nav');
    if (!nav) { return 64; }
    var rect = nav.getBoundingClientRect();
    return Math.max(58, Math.round(rect.bottom + 8));
  }

  function firstVisible(selectors) {
    var list = selectors.split(',');
    for (var i = 0; i < list.length; i++) {
      var sel = list[i].trim();
      if (!sel) { continue; }
      var el = document.querySelector(sel);
      if (el && !el.hidden && el.offsetWidth > 0 && el.offsetHeight > 0) {
        return el;
      }
    }
    return null;
  }

  /* ------------------------------------------------ 页面与角色自动识别库 -- */

  function getPageGuide() {
    if (endpoint === 'index') {
      if (role === 'teacher') {
        return {
          pageLabel: '导师工作台',
          steps: [
            {
              selector: '.workbench-brief',
              title: '导师评审待办与本批节奏',
              desc: batchRuleText() + ' 待评项目需给出 0–100 分整数评分与具体评语；推荐后进入学院终审，终审前可随时撤回重评。',
              tryLabel: '前往评审中心查看',
              tryHref: '/reviews'
            },
            {
              selector: '.metric-pods',
              title: '评审统计',
              desc: '汇总全校待评审项目数、累计已评项目数与平均评分，点击对应摘要项可快速跳转。'
            },
            {
              selector: '.bento-home',
              title: '待评项目与快捷入口',
              desc: '左侧直接打开待评项目查阅立项书附件与预算；右侧汇总常用工具与校内人工咨询。',
              fallbackAlign: 'left'
            },
            {
              selector: '#btn-page-help',
              title: '随时手动打开页面帮助',
              desc: '系统不会在首次访问时自动打断，切换到任意页面后点击右上角「? 帮助」即可查看本页说明。'
            }
          ]
        };
      }

      if (role === 'admin') {
        return {
          pageLabel: '管理员工作台',
          steps: [
            {
              selector: '.workbench-brief',
              title: '全校待办事项与批次政策',
              desc: batchRuleText() + ' 终审不予立项须填写具体拒绝理由并通知学生；已立项项目在登记首笔经费或提交结题前可撤回终审。',
              tryLabel: '打开数据看板',
              tryHref: '/admin/analytics'
            },
            {
              selector: '.metric-pods',
              title: '学院终审与结题验收摘要',
              desc: '这里是待立项审批、结题待验收、项目总数和在册学生数，点击前三项可查看对应项目。'
            },
            {
              selector: '.floating-pill .nav-drop',
              title: '管理中心菜单',
              desc: '点击或悬停顶部「管理中心 ▾」，可维护申报批次、导入学籍名册 CSV、重置用户密码及配置系统参数。'
            },
            {
              selector: '#btn-page-help',
              title: '按需唤起页面指引',
              desc: '在数据看板、名册管理或系统设置等任意页面，点击右上角「? 帮助」都会识别当前页并给出说明。'
            }
          ]
        };
      }

      return {
        pageLabel: '学生工作台',
        steps: [
          {
            selector: '.workbench-brief',
            title: uname + '，当前待办与申报批次',
            desc: batchRuleText() + ' 申报需满足：简介 ≥50 字（建议 120 字以上）、团队含负责人上限 5 人、附件支持 PDF/DOCX/PNG/JPG（≤10MB）。',
            tryLabel: '前往项目申报',
            tryHref: '/projects/new'
          },
          {
            selector: '.metric-pods',
            title: '我的项目数量',
            desc: '你负责、参与、待评审和已立项的项目数量，点击可查看对应项目。'
          },
          {
            selector: '.bento-home',
            title: '近期项目与常用功能',
            desc: '左侧直达你正在推进的项目详情页管理队友与经费；右侧汇总模板下载、通知中心、AI 答疑与人工咨询。',
            fallbackAlign: 'left'
          },
          {
            selector: '#btn-page-help',
            title: '手动打开页面帮助',
            desc: '进入申报、详情或政策答疑等任意页面后，点击右上角「? 帮助」即可查看对应页面的操作说明。'
          }
        ]
      };
    }

    if (endpoint === 'projects.new_project' || endpoint === 'projects.edit_project') {
      var isEdit = endpoint === 'projects.edit_project';
      return {
        pageLabel: isEdit ? '编辑申报材料' : '项目申报页',
        steps: [
          {
            selector: '.head-actions',
            title: '标准模板下载与示例填充',
            desc: '可先下载标准 .docx 申报书模板填写；如需快速熟悉表单与体检效果，可点击下方按钮填入一组规范示例。',
            tryLabel: '填入示例并运行规范体检',
            tryAction: function () {
              var btn = document.getElementById('fill-sample');
              if (btn) { btn.click(); }
            }
          },
          {
            selector: '#project-form',
            title: '填写与撤回',
            desc: '支持先「保存草稿」或直接「提交评审」（附件支持 PDF/DOCX/PNG/JPG，≤10MB）。提交后在导师评审前可随时撤回修改，已填内容完整保留。'
          },
          {
            selector: '#precheck-panel',
            title: '规范体检与申报建议面板',
            desc: '检查名称、简介、类别、预算、团队人数和附件并给出评分；需要时可获取申报建议并复制，建议会标明实际来源。',
            tryLabel: '立即运行规范体检',
            tryAction: function () {
              var btn = document.getElementById('btn-precheck');
              if (btn) { btn.click(); }
            }
          }
        ]
      };
    }

    if (endpoint === 'projects.project_detail') {
      var hero = document.querySelector('[data-project-status]');
      var st = hero ? hero.dataset.projectStatus : '';
      var rem = hero ? (hero.dataset.budgetRemaining || '') : '';
      var tot = hero ? (hero.dataset.budgetTotal || '') : '';
      var statusTip = st === 'approved'
        ? ('当前处于第 4 阶段（中期实施）：批准经费 ' + tot + '，剩余可报销余量 ' + rem + '。登记阶段日志与经费后，可由负责人上传结题报告进入验收。')
        : (st === 'pending_review'
          ? '当前处于第 2 阶段（待导师评审）：导师审批前，负责人可点击右上角「撤回修改」退回草稿，已填表单、附件与团队成员全部保留。'
          : (st === 'completed'
            ? '当前处于第 5 阶段（结题归档）：项目已验收通过，编辑、进度与经费台账均已只读锁定留档。'
            : (st === 'returned'
              ? '当前申报被退回修改：请先查阅下方导师评审意见，按意见修改后重新提交评审。'
              : '五步节点实时标出当前项目所处阶段，被退回或终止的节点也会醒目提示。')));
      var budgetTip = st === 'approved'
        ? ('当前批准总预算 ' + tot + '，剩余可用 ' + rem + '。系统实时校验「已用 + 剩余 = 总预算」，超支支出会精确到分拦截且不入库。')
        : '系统严格核算「已用经费 + 剩余预算 = 总预算」，超额支出会被精确到分拦截且不入库；结题归档后自动只读锁定。';
      return {
        pageLabel: '项目详情页',
        steps: [
          {
            selector: '.card--steps',
            title: '项目所处阶段',
            desc: statusTip
          },
          {
            selector: '.view-tabs',
            title: '分段视图切换',
            desc: '支持点击或键盘左右方向键按「项目概览」「经费与进度」「评审与记录」聚焦查阅，无需刷新页面。',
            preferDock: 'right',
            tryLabel: '切换查看「经费与进度」',
            tryAction: function () {
              var tab = document.querySelector('[data-view-tab="execution"]');
              if (tab) { tab.click(); }
            }
          },
          {
            selector: '[data-section="execution"]',
            title: '经费防超支台账与实施日志',
            desc: budgetTip
          },
          {
            selector: '.detail-aside',
            title: '团队协作与角色审批工作区',
            desc: '草稿/退回阶段负责人可输入 12 位学号邀请队友（含负责人上限 5 人，待确认邀请亦计入名额）；导师评审、管理员终审与撤回操作按权限在此置顶。'
          }
        ]
      };
    }

    if (endpoint === 'projects.project_list') {
      return {
        pageLabel: role === 'student' ? '我的项目列表' : '全校项目列表',
        steps: [
          {
            selector: '.filter-bar',
            title: '多条件组合筛选',
            desc: '支持按所属批次、所处状态、项目类别以及项目名称/负责人关键词快速定位目标项目。'
          },
          {
            selector: '.table-wrap, .empty-state',
            title: '整行点击直达详情',
            desc: '点击列表中的任意一行即可进入项目详情页，查看五步流程、下载申报书附件或登记进度与经费。'
          }
        ]
      };
    }

    if (endpoint === 'ai.qa_page') {
      return {
        pageLabel: 'AI 政策答疑',
        steps: [
          {
            selector: '.qa-nav-list',
            title: '四大政策专题分类',
            desc: '按文档格式规范、申报流程节点、经费报销规则与其他咨询分类组织，切换分类即可查看对应高频快问。'
          },
          {
            selector: '.chat-panel',
            title: '多轮对话与转人工指引',
            desc: '支持连续提问并标明回答依据与来源；超出政策范围或涉及个人账号的问题不作猜测，自动给出校内人工咨询指引。',
            tryLabel: '试问一条热门政策问题',
            tryAction: function () {
              var starter = document.querySelector('[data-starter]') || document.querySelector('.qa-quick-btn');
              if (starter) { starter.click(); }
            }
          }
        ]
      };
    }

    if (endpoint === 'workflow.analytics') {
      return {
        pageLabel: '全校数据看板',
        steps: [
          {
            selector: '.kpi-grid',
            title: '六项核心指标紧凑摘要',
            desc: '集中呈现全校申报总数、已立项、已结题、批准总经费、已用经费与剩余经费六项关键数据。'
          },
          {
            selector: '.layout-2col--even',
            title: '类别分布与五阶段管道',
            desc: '左图按三大项目类别对比申报量，右图按阶段展示全校项目管道分布并支持点击筛选。'
          },
          {
            selector: '.page-hero .btn-primary',
            title: '一键导出统计报表',
            desc: '点击右上角按钮可导出带 UTF-8 BOM 的 CSV 全量明细表，支持直接用 Excel 打开汇报。'
          }
        ]
      };
    }

    if (endpoint === 'workflow.review_list') {
      return {
        pageLabel: '导师评审中心',
        steps: [
          {
            selector: '.review-grid, .section:first-of-type .card',
            title: '待评审申报队列',
            desc: '按提交先后展示待评项目摘要、经费与团队人数，点击「查阅材料并评审」即可下载申报书并打分评阅。'
          },
          {
            selector: '.section:last-of-type',
            title: '历史评审记录与撤回重评',
            desc: '下方保留最近 50 条评审记录；若提交后需修改结论，在学院终审前可随时点进项目详情撤回评审。'
          }
        ]
      };
    }

    if (endpoint === 'projects.admin_batches') {
      return {
        pageLabel: '申报批次管理',
        steps: [
          {
            selector: '.layout-2col > section:first-child',
            title: '批次开放与停用控制',
            desc: '学生新建申报仅可选择「开放中」批次；停用批次后停止接收新申报，该批次下已有项目仍可正常推进。'
          },
          {
            selector: '.layout-2col > section:last-child',
            title: '创建新批次与经费红线',
            desc: '设定批次起止日期与单项资助上限后，学生提交评审与规范体检均会自动按该上限校验预算。'
          }
        ]
      };
    }

    if (endpoint === 'auth.admin_roster') {
      return {
        pageLabel: '在校生名册',
        steps: [
          {
            selector: '.layout-2col > section:first-child',
            title: '学籍录入与 CSV 批量导入',
            desc: '学生注册依赖本名册做 12 位学号+姓名实名核验。CSV 自动兼容 UTF-8 与 GBK，已有学号自动更新。'
          },
          {
            selector: '.layout-2col > section:last-child',
            title: '实名注册状态核查',
            desc: '支持按学号、姓名、学院即时检索，快速确认学生是否已完成账号注册。'
          }
        ]
      };
    }

    if (endpoint === 'auth.admin_users') {
      return {
        pageLabel: '用户管理',
        steps: [
          {
            selector: '.card',
            title: '全校账号与密码重置',
            desc: '可查看所有学生、导师与管理员账号。点击「重置密码」会将学生密码重置为学号后 6 位（教职工为 123456），并推送改密提醒。'
          }
        ]
      };
    }

    if (endpoint === 'ai.admin_settings') {
      return {
        pageLabel: '系统设置',
        steps: [
          {
            selector: '.mode-options',
            title: 'AI 三级降级模式',
            desc: '支持「云端 API → 本机 Ollama → 内置规则/知识库」自动降级，密钥仅保存在本机数据库中，支持校内离线演示。'
          },
          {
            selector: '.layout-2col > .stack:last-child > section:first-child',
            title: '教务人工服务窗口配置',
            desc: '保存核实后的真实联系方式后，登录页忘记密码指引与工作台将实时联动展示；默认未核实占位值仅在演示模式标明「演示示例」，非演示环境自动隐藏。'
          }
        ]
      };
    }

    if (endpoint === 'projects.notifications') {
      return {
        pageLabel: '通知中心',
        steps: [
          {
            selector: '.invite-grid, .message-list, .card',
            title: '组队邀请处理与站内通知',
            desc: '队友发来的组队邀请可在此直接同意或拒绝；导师评审结果、学院立项通知与密码重置提醒也会实时送达。'
          }
        ]
      };
    }

    return {
      pageLabel: '修改密码',
      steps: [
        {
          selector: '.card',
          title: '更新个人登录密码',
          desc: '输入当前密码并设置不少于 6 位的新密码，保存后当前登录会话保持有效，初始密码提醒条也会自动解除。'
        }
      ]
    };
  }

  /* ---------------------------------------------- 聚光灯导览渲染与控制 -- */

  var state = {
    open: false,
    overviewMode: false,
    spec: null,
    index: 0,
    layer: null,
    spotlight: null,
    backdrop: null,
    card: null,
    prevFocus: null
  };

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function showSubtitle(text) {
    var old = document.getElementById('guide-subtitle');
    if (old) { old.remove(); }

    var bar = document.createElement('div');
    bar.className = 'guide-subtitle';
    bar.id = 'guide-subtitle';
    bar.setAttribute('role', 'status');
    bar.innerHTML = '<span class="guide-subtitle-star">•</span><span>' + esc(text) + '</span>';
    document.body.appendChild(bar);

    setTimeout(function () { bar.classList.add('is-hiding'); }, 2600);
    setTimeout(function () { if (bar.parentNode) { bar.remove(); } }, 2900);
  }

  function closeGuide() {
    state.open = false;
    state.overviewMode = false;
    if (portalShell) {
      portalShell.inert = false;
      portalShell.removeAttribute('inert');
    }
    if (state.layer && state.layer.parentNode) {
      state.layer.remove();
    }
    state.layer = state.spotlight = state.backdrop = state.card = null;
    window.removeEventListener('resize', positionActiveStep);
    window.removeEventListener('scroll', positionActiveStep, true);
    document.removeEventListener('keydown', onKeyDown);
    if (state.prevFocus && typeof state.prevFocus.focus === 'function') {
      try { state.prevFocus.focus(); } catch (e) {}
    }
    state.prevFocus = null;
  }

  function positionActiveStep() {
    if (!state.open || !state.card) { return; }

    if (state.overviewMode) {
      if (state.spotlight) { state.spotlight.style.opacity = '0'; }
      if (state.backdrop) { state.backdrop.hidden = false; }
      state.card.classList.add('guide-card--center');
      return;
    }

    state.card.classList.remove('guide-card--center');
    var step = state.spec.steps[state.index];
    var target = step && step.selector ? firstVisible(step.selector) : null;

    if (!target) {
      if (state.spotlight) { state.spotlight.style.opacity = '0'; }
      if (state.backdrop) { state.backdrop.hidden = false; }
      state.card.classList.add('guide-card--center');
      return;
    }

    if (state.backdrop) { state.backdrop.hidden = true; }
    var rect = target.getBoundingClientRect();
    var pad = 6;
    var vw = window.innerWidth || 1280;
    var vh = window.innerHeight || 720;
    var isNavTarget = !!target.closest('#floating-nav');
    var navSafeTop = isNavTarget ? 4 : getNavSafeTop();

    var sTop = Math.max(navSafeTop, rect.top - pad);
    var sBottom = Math.min(vh - 8, rect.bottom + pad);
    var sLeft = Math.max(6, rect.left - pad);
    var sRight = Math.min(vw - 6, rect.right + pad);
    var sWidth = Math.max(24, sRight - sLeft);
    var sHeight = Math.max(24, sBottom - sTop);

    var baseR = parseFloat(window.getComputedStyle(target).borderTopLeftRadius) || 0;
    var spotRadius = (baseR > 0 ? Math.min(12, Math.round(baseR + 2)) : 8) + 'px';

    state.spotlight.style.opacity = '1';
    state.spotlight.style.top = sTop + 'px';
    state.spotlight.style.left = sLeft + 'px';
    state.spotlight.style.width = sWidth + 'px';
    state.spotlight.style.height = sHeight + 'px';
    state.spotlight.style.borderRadius = spotRadius;

    var cw = state.card.offsetWidth || 400;
    var ch = state.card.offsetHeight || 220;
    var gap = 12;
    var cardMinTop = isNavTarget ? Math.max(12, Math.round(sBottom + 8)) : navSafeTop;
    if (isNavTarget && cardMinTop + ch > vh - 12) {
      cardMinTop = 12;
    }

    function overlapArea(ax, ay, aw, ah, bx, by, bw, bh) {
      var ox = Math.max(0, Math.min(ax + aw, bx + bw) - Math.max(ax, bx));
      var oy = Math.max(0, Math.min(ay + ah, by + bh) - Math.max(ay, by));
      return ox * oy;
    }

    var protectedBoxes = [];
    var pMinX = Infinity, pMinY = Infinity, pMaxX = -Infinity, pMaxY = -Infinity;
    document.querySelectorAll('.metric-pod, .kpi-card').forEach(function (el) {
      if (target && (el === target || target.contains(el))) { return; }
      var r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        var box = { x: r.left - 4, y: r.top - 4, w: r.width + 8, h: r.height + 8 };
        protectedBoxes.push(box);
        pMinX = Math.min(pMinX, box.x);
        pMinY = Math.min(pMinY, box.y);
        pMaxX = Math.max(pMaxX, box.x + box.w);
        pMaxY = Math.max(pMaxY, box.y + box.h);
      }
    });
    var hasProtected = protectedBoxes.length > 0;

    function clampPos(t, l) {
      var minT = Math.min(cardMinTop, Math.max(12, vh - ch - 12));
      return {
        top: Math.round(Math.min(Math.max(minT, t), Math.max(minT, vh - ch - 12))),
        left: Math.round(Math.min(Math.max(12, l), Math.max(12, vw - cw - 12)))
      };
    }

    var centerX = Math.round((vw - cw) / 2);
    var rightX = vw - cw - 14;
    var targetCenterX = Math.round(sLeft + (sWidth - cw) / 2);
    var targetCenterY = Math.round(sTop + (sHeight - ch) / 2);
    var bottomEdgeY = vh - ch - 12;
    var candidates = [];

    if (step.preferDock === 'right') {
      candidates.push(clampPos(targetCenterY, sLeft + sWidth + gap));
    }
    candidates.push(clampPos(sTop + sHeight + gap, sLeft));
    candidates.push(clampPos(sTop + sHeight + gap, rightX));
    candidates.push(clampPos(sTop + sHeight + gap, targetCenterX));
    candidates.push(clampPos(sTop - ch - gap, sLeft));
    candidates.push(clampPos(sTop - ch - gap, rightX));
    candidates.push(clampPos(sTop - ch - gap, targetCenterX));
    candidates.push(clampPos(sTop, sLeft + sWidth + gap));
    candidates.push(clampPos(targetCenterY, sLeft + sWidth + gap));
    candidates.push(clampPos(sTop + sHeight - ch, sLeft + sWidth + gap));
    candidates.push(clampPos(sTop, sLeft - cw - gap));
    candidates.push(clampPos(targetCenterY, sLeft - cw - gap));
    candidates.push(clampPos(sTop + sHeight - ch, sLeft - cw - gap));

    if (hasProtected) {
      candidates.push(clampPos(pMaxY + gap, sLeft));
      candidates.push(clampPos(pMaxY + gap, 14));
      candidates.push(clampPos(pMaxY + gap, centerX));
      candidates.push(clampPos(pMaxY + gap, rightX));
      candidates.push(clampPos(pMinY - ch - gap, sLeft));
      candidates.push(clampPos(pMinY - ch - gap, 14));
      candidates.push(clampPos(pMinY - ch - gap, centerX));
      candidates.push(clampPos(pMinY - ch - gap, rightX));
      candidates.push(clampPos(sTop, pMinX - cw - gap));
      candidates.push(clampPos(sTop, pMaxX + gap));
    }

    if (step.fallbackAlign === 'left') {
      candidates.push(clampPos(bottomEdgeY, Math.max(12, sLeft + 10)));
      candidates.push(clampPos(bottomEdgeY, 12));
      candidates.push(clampPos(bottomEdgeY, centerX));
      candidates.push(clampPos(bottomEdgeY, rightX));
    } else {
      candidates.push(clampPos(bottomEdgeY, rightX));
      candidates.push(clampPos(bottomEdgeY, centerX));
      candidates.push(clampPos(bottomEdgeY, 12));
    }
    candidates.push(clampPos(cardMinTop, 12));
    candidates.push(clampPos(cardMinTop, centerX));
    candidates.push(clampPos(cardMinTop, rightX));

    var best = candidates[0];
    var bestPenalty = Infinity;
    for (var ci = 0; ci < candidates.length; ci++) {
      var cand = candidates[ci];
      var spotOverlap = overlapArea(cand.left, cand.top, cw, ch, sLeft, sTop, sWidth, sHeight);
      var podOverlap = 0;
      for (var pi = 0; pi < protectedBoxes.length; pi++) {
        var pb = protectedBoxes[pi];
        podOverlap += overlapArea(cand.left, cand.top, cw, ch, pb.x, pb.y, pb.w, pb.h);
      }
      var penalty = spotOverlap * 4 + podOverlap * 6 + ci * 2;
      if (penalty < bestPenalty) {
        bestPenalty = penalty;
        best = cand;
        if (spotOverlap === 0 && podOverlap === 0) { break; }
      }
    }

    state.card.style.top = Math.round(best.top) + 'px';
    state.card.style.left = Math.round(best.left) + 'px';
  }

  function ensureTargetInView(callback) {
    if (state.overviewMode) { callback(); return; }
    var step = state.spec.steps[state.index];
    var target = step && step.selector ? firstVisible(step.selector) : null;
    if (!target || target.closest('#floating-nav')) { callback(); return; }

    var rect = target.getBoundingClientRect();
    var vw = window.innerWidth || 1280;
    var vh = window.innerHeight || 720;
    var cw = (state.card && state.card.offsetWidth) || 400;
    var ch = (state.card && state.card.offsetHeight) || 220;
    var navSafe = getNavSafeTop();
    var pad = 6;
    var gap = 12;
    var curScroll = window.pageYOffset || document.documentElement.scrollTop || 0;

    var canSide = ((vw - (rect.right + pad)) >= cw + gap + 12)
      || ((rect.left - pad) >= cw + gap + 12);
    var delta = 0;

    if (rect.height > vh - navSafe - 32) {
      if (rect.top < navSafe - 4 || rect.top > navSafe + 32) {
        delta = rect.top - navSafe;
      }
    } else if (!canSide) {
      var needBottom = ch + gap + 18;
      var effectiveBottom = rect.bottom + pad;
      document.querySelectorAll('.metric-pod, .kpi-card').forEach(function (el) {
        if (el === target || target.contains(el)) { return; }
        var pr = el.getBoundingClientRect();
        if (pr.width > 0 && pr.height > 0 && pr.top >= rect.top && pr.top <= rect.bottom + pad + ch + gap + 24) {
          effectiveBottom = Math.max(effectiveBottom, pr.bottom + 4);
        }
      });
      if (rect.top - pad < navSafe) {
        delta = (rect.top - pad) - navSafe;
      } else if (vh - effectiveBottom < needBottom) {
        var wantUp = needBottom - (vh - effectiveBottom);
        var maxUp = Math.max(0, (rect.top - pad) - navSafe);
        delta = Math.min(wantUp, maxUp);
      }
    } else if (rect.top - pad < navSafe || rect.bottom + pad > vh - 24) {
      var idealTop = Math.max(navSafe + pad, Math.round((vh + navSafe - rect.height) / 2));
      delta = rect.top - idealTop;
    }

    var targetScroll = Math.max(0, Math.round(curScroll + delta));
    if (Math.abs(targetScroll - curScroll) > 4) {
      window.scrollTo(0, targetScroll);
    }
    callback();
  }

  function renderCard() {
    if (!state.card || !state.spec) { return; }
    var steps = state.spec.steps;
    var total = steps.length;
    var step = steps[state.index];

    var html = '<div class="guide-top">'
      + '<span class="guide-page-pill">当前页面：' + esc(state.spec.pageLabel) + '</span>'
      + '<div class="guide-top-right">'
      + '<button type="button" class="guide-mode-switch" data-guide-act="toggle-mode">'
      + (state.overviewMode ? '分步指引' : '本页速览')
      + '</button>'
      + '<button type="button" class="guide-close-x" data-guide-act="close" aria-label="关闭帮助">×</button>'
      + '</div></div>';

    if (state.overviewMode) {
      html += '<h3 class="guide-title">' + esc(state.spec.pageLabel) + ' · 功能速览</h3>'
        + '<p class="guide-desc">点击任意条目可直接定位到对应功能区域：</p>'
        + '<div class="guide-overview-list">';
      steps.forEach(function (s, idx) {
        html += '<div class="guide-overview-item" data-guide-jump="' + idx + '">'
          + '<strong>' + (idx + 1) + '. ' + esc(s.title) + '</strong>'
          + '<span>' + esc(s.desc) + '</span>'
          + '</div>';
      });
      html += '</div>';
    } else {
      html += '<h3 class="guide-title">' + esc(step.title) + '</h3>'
        + '<p class="guide-desc">' + esc(step.desc) + '</p>';

      if (step.tryLabel && (step.tryHref || step.tryAction)) {
        html += '<div class="guide-try-wrap">';
        if (step.tryHref) {
          html += '<a class="guide-try-btn" href="' + esc(step.tryHref) + '" data-guide-act="try-link">' + esc(step.tryLabel) + '</a>';
        } else {
          html += '<button type="button" class="guide-try-btn" data-guide-act="try-fn">' + esc(step.tryLabel) + '</button>';
        }
        html += '</div>';
      }

      if (total > 1) {
        html += '<div class="guide-dots" aria-label="步骤 ' + (state.index + 1) + ' / ' + total + '">';
        for (var i = 0; i < total; i++) {
          html += '<span class="guide-dot' + (i === state.index ? ' is-active' : '') + '"></span>';
        }
        html += '</div>';
      }
    }

    html += '<div class="guide-foot">'
      + '<div class="guide-skip-actions">'
      + '<button type="button" class="guide-skip-trigger" data-guide-act="close">关闭引导</button>'
      + '</div>'
      + '<div class="guide-nav-btns">';
    if (!state.overviewMode && state.index > 0) {
      html += '<button type="button" class="btn btn-sm btn-ghost" data-guide-act="prev">上一步</button>';
    }
    if (state.overviewMode) {
      html += '<button type="button" class="btn btn-sm btn-primary" data-guide-act="done">知道了</button>';
    } else if (state.index < total - 1) {
      html += '<button type="button" class="btn btn-sm btn-primary" data-guide-act="next">下一步 →</button>';
    } else {
      html += '<button type="button" class="btn btn-sm btn-primary" data-guide-act="done">完成</button>';
    }
    html += '</div></div>';

    state.card.innerHTML = html;
    ensureTargetInView(positionActiveStep);
  }

  function onCardClick(e) {
    var jump = e.target.closest('[data-guide-jump]');
    if (jump) {
      state.index = parseInt(jump.dataset.guideJump, 10) || 0;
      state.overviewMode = false;
      renderCard();
      return;
    }

    var actEl = e.target.closest('[data-guide-act]');
    if (!actEl) { return; }
    var act = actEl.dataset.guideAct;

    if (act === 'close') {
      closeGuide();
    } else if (act === 'done') {
      closeGuide();
      showSubtitle('如需再次查看指引，可随时点击顶栏「? 帮助」按钮');
    } else if (act === 'toggle-mode') {
      state.overviewMode = !state.overviewMode;
      renderCard();
    } else if (act === 'prev') {
      if (state.index > 0) { state.index--; renderCard(); }
    } else if (act === 'next') {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (act === 'try-fn') {
      var step = state.spec.steps[state.index];
      if (step && typeof step.tryAction === 'function') {
        step.tryAction();
        setTimeout(positionActiveStep, 180);
        setTimeout(positionActiveStep, 420);
      }
    }
  }

  function onKeyDown(e) {
    if (!state.open) { return; }
    if (e.key === 'Escape') {
      closeGuide();
    } else if (e.key === 'ArrowRight' && !state.overviewMode) {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (e.key === 'ArrowLeft' && !state.overviewMode) {
      if (state.index > 0) { state.index--; renderCard(); }
    }
  }

  function openGuide(startOverview) {
    if (state.open) { closeGuide(); }
    var oldSub = document.getElementById('guide-subtitle');
    if (oldSub) { oldSub.remove(); }
    state.prevFocus = document.activeElement;
    state.spec = getPageGuide();
    state.index = 0;
    state.overviewMode = !!startOverview;
    state.open = true;

    if (portalShell) {
      portalShell.inert = true;
    }

    var layer = document.createElement('div');
    layer.className = 'guide-layer';
    layer.id = 'guide-layer';
    layer.addEventListener('click', function (e) {
      if (e.target === layer) {
        e.preventDefault();
        e.stopPropagation();
      }
    });

    var backdrop = document.createElement('div');
    backdrop.className = 'guide-backdrop-fallback';
    backdrop.hidden = true;
    backdrop.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      closeGuide();
    });

    var spotlight = document.createElement('div');
    spotlight.className = 'guide-spotlight';

    var card = document.createElement('div');
    card.className = 'guide-card';
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-modal', 'true');
    card.setAttribute('aria-label', state.spec.pageLabel + '功能引导');
    card.tabIndex = -1;
    card.addEventListener('click', onCardClick);

    layer.appendChild(backdrop);
    layer.appendChild(spotlight);
    layer.appendChild(card);
    document.body.appendChild(layer);

    state.layer = layer;
    state.backdrop = backdrop;
    state.spotlight = spotlight;
    state.card = card;

    window.addEventListener('resize', positionActiveStep);
    window.addEventListener('scroll', positionActiveStep, true);
    document.addEventListener('keydown', onKeyDown);

    renderCard();
    try { card.focus({ preventScroll: true }); } catch (e) {}
  }

  if (helpBtn) {
    helpBtn.addEventListener('click', function () {
      openGuide(false);
    });
  }
})();
