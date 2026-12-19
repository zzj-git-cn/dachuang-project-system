/* ==========================================================================
   GCU Aura 智能页面感知与聚光灯交互导览引擎（静态资源全自托管原生 JS）
   支持：
   1. 自动识别当前所在页面、用户角色与实时业务上下文（开放批次、截止日期、预算余额）
   2. 跳过单击直出（另提供一键「不再自动提醒」），并给 .portal-shell 加 inert 防止键盘穿透
   3. 导览卡片自动避让 .metric-pod / .kpi-card 核心指标舱，绝不遮挡关键数字
   4. 导览内嵌交互式「试一试」动作，引领点击和尝试核心功能
   ========================================================================== */

(function () {
  'use strict';

  var body = document.body;
  if (!body || !body.dataset.uid) { return; }

  var uid = body.dataset.uid;
  var role = body.dataset.role || 'student';
  var uname = body.dataset.uname || '同学';
  var endpoint = body.dataset.endpoint || 'index';
  var loginSeq = body.dataset.loginSeq || 'default';
  var batchName = body.dataset.batchName || '';
  var batchEnd = body.dataset.batchEnd || '';
  var batchCap = body.dataset.batchCap || '';

  var NEVER_KEY = 'gcu_guide_never_' + uid;
  var SEEN_KEY = 'gcu_guide_seen_' + uid;
  var SESSION_KEY = 'gcu_guide_seen_' + uid + '_' + loginSeq;

  var helpBtn = document.getElementById('btn-page-help');
  var portalShell = document.querySelector('.portal-shell');

  function batchRuleText() {
    if (!batchName) {
      return '当前暂无开放接收新申报的批次，已立项项目仍可正常登记实施进度与经费。';
    }
    return '当前主开放批次「' + batchName + '」截止日期为 ' + batchEnd + '，单项资助上限 ' + batchCap + '。';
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
              selector: '.spotlight-stage',
              title: '导师评审规则与本批节奏',
              desc: batchRuleText() + ' 待评项目需给出 0–100 分整数评分与具体评语；推荐后进入学院终审，终审前可随时撤回重评。',
              tryLabel: '↗ 前往评审中心查看',
              tryHref: '/reviews'
            },
            {
              selector: '.metric-pods',
              title: '评审待办与均分统计',
              desc: '实时呈现全校待评审项目数、您累计已评项目数及历史平均给分，点击卡片可快速跳转。'
            },
            {
              selector: '.bento-home',
              title: '待评清单与常用功能直达',
              desc: '左侧直接点开待评项目查阅立项书附件与预算；右侧提供政策答疑、通知中心与密码管理入口。',
              fallbackAlign: 'left'
            },
            {
              selector: '#btn-page-help',
              title: '跨页面自动识别帮助',
              desc: '切换到任意页面后点击右上角「? 帮助」，系统会自动识别所在页面并给出对应的功能说明。'
            }
          ]
        };
      }

      if (role === 'admin') {
        return {
          pageLabel: '管理员工作台',
          steps: [
            {
              selector: '.spotlight-stage',
              title: '全校大创统筹与审批规则',
              desc: batchRuleText() + ' 终审不予立项须填写具体拒绝理由并自动通知学生；已立项项目在登记首笔经费或提交结题前可撤回终审。',
              tryLabel: '↗ 打开数据看板体验',
              tryHref: '/admin/analytics'
            },
            {
              selector: '.metric-pods',
              title: '学院终审与结题验收待办',
              desc: '优先置顶导师已推荐的「待立项审批」与学生已提交的「结题待验收」项目数，点击即可筛选处理。'
            },
            {
              selector: '.floating-pill .nav-drop',
              title: '管理中心聚合菜单',
              desc: '悬停或点击顶部「管理中心 ▾」，可随时维护申报批次、导入学籍名册 CSV、重置用户密码及配置 AI 接口。'
            },
            {
              selector: '#btn-page-help',
              title: '随时唤起页面专属指引',
              desc: '无论您在数据看板、名册管理还是系统设置页，点击「? 帮助」都会自动识别当前页面并解读功能。'
            }
          ]
        };
      }

      return {
        pageLabel: '学生工作台',
        steps: [
          {
            selector: '.spotlight-stage',
            title: uname + '，本批大创申报要点',
            desc: batchRuleText() + ' 申报需满足：简介 ≥50 字（建议 120 字以上）、团队含负责人上限 5 人、附件支持 PDF/DOCX/PNG/JPG（≤10MB）。',
            tryLabel: '↗ 前往项目申报体验',
            tryHref: '/projects/new'
          },
          {
            selector: '.metric-pods',
            title: '个人项目进展一目了然',
            desc: '四张指标舱分别统计你负责、参与、待导师评审与已立项的项目，点击任意卡片即可按对应状态筛选。'
          },
          {
            selector: '.bento-home',
            title: '近期项目与快捷功能矩阵',
            desc: '左侧直达你正在推进的项目详情页管理队友与经费；右侧汇总项目申报、通知中心、AI 政策答疑与模板下载。',
            fallbackAlign: 'left'
          },
          {
            selector: '#btn-page-help',
            title: '智能识别所在页面的帮助按钮',
            desc: '进入申报、详情或 AI 答疑等任意页面后，点击右上角「? 帮助」即可自动识别当前页面并引导操作。'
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
            desc: '可先下载标准 .docx 申报书模板填写；想快速体验申报与体检效果，可点击下方按钮自动填入一组规范示例。',
            tryLabel: '⚡ 帮我填入示例并自动体检',
            tryAction: function () {
              var btn = document.getElementById('fill-sample');
              if (btn) { btn.click(); }
            }
          },
          {
            selector: '#project-form',
            title: '立项表单与无损撤回机制',
            desc: '支持先「保存草稿」或直接「提交评审」（附件支持 PDF/DOCX/PNG/JPG，≤10MB）。提交后在导师评审前可随时撤回修改，数据完整保留。'
          },
          {
            selector: '#precheck-panel',
            title: 'AI 申报规范体检仪表盘',
            desc: '从名称字数、简介结构要素、预算上限、团队人数与附件 6 个维度打分诊断，还可调用大模型生成润色建议。',
            tryLabel: '⚡ 立即运行一次快速体检',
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
            title: '五步全周期流程节点',
            desc: statusTip
          },
          {
            selector: '.view-tabs',
            title: '分段视图丝滑切换',
            desc: '支持点击或键盘左右方向键按「项目概览」「经费与进度」「评审与记录」聚焦查阅，无需刷新页面。',
            preferDock: 'right',
            tryLabel: '⚡ 切换查看「经费与进度」',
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
            title: '多轮对话与防胡说转人工',
            desc: '支持连续提问并保留上下文对话流；遇到超出政策范围或涉及个人账号的问题绝不编造，会自动附上教务办人工窗口。',
            tryLabel: '⚡ 试问一条热门政策问题',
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
            title: '立项与经费执行核心指标',
            desc: '实时汇总全校累计申报总数、立项率、结题数以及已立项项目的批准总经费、已用金额与整体执行率。'
          },
          {
            selector: '.layout-2col--even',
            title: '类别与状态可视化分布',
            desc: '左图按三大项目类别对比申报量，右图按真实占比呈现各状态项目分布，直观掌控全校推进节奏。'
          },
          {
            selector: '.page-hero .btn-primary',
            title: '一键导出统计报表',
            desc: '点击右上角按钮可导出带 UTF-8 BOM 的 CSV 全量明细表，支持直接用 Excel 打开做进一步院系汇报。'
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
            desc: '设定批次起止日期与单项资助上限后，学生提交评审与 AI 体检均会自动按该上限校验预算。'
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
            desc: '学生注册依赖本名册做 12 位学号+姓名实名核验（不直连教务系统）。CSV 自动兼容 UTF-8 与 GBK，已有学号自动更新。'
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
            title: 'AI 三级优雅降级模式',
            desc: '支持「云端 API → 本机 Ollama → 内置 BM25 政策规则库」自动无缝降级，密钥仅保存在本机数据库中，支持校园内网独立部署协同及本地免外网演示。'
          },
          {
            selector: '.layout-2col > .stack:last-child > section:first-child',
            title: '教务人工服务窗口全局同步',
            desc: '更新联系人、电话、邮箱与办公地点后，登录页忘记密码指引、工作台与 AI 转人工卡片将立即同步生效。'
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

  function showSubtitleAndPulse(text) {
    var old = document.getElementById('guide-subtitle');
    if (old) { old.remove(); }

    var bar = document.createElement('div');
    bar.className = 'guide-subtitle';
    bar.id = 'guide-subtitle';
    bar.setAttribute('role', 'status');
    bar.innerHTML = '<span class="guide-subtitle-star">✦</span><span>' + esc(text) + '</span>';
    document.body.appendChild(bar);

    if (helpBtn) {
      helpBtn.classList.remove('is-pulsing');
      void helpBtn.offsetWidth;
      helpBtn.classList.add('is-pulsing');
      setTimeout(function () { helpBtn.classList.remove('is-pulsing'); }, 3600);
    }

    setTimeout(function () { bar.classList.add('is-hiding'); }, 3600);
    setTimeout(function () { if (bar.parentNode) { bar.remove(); } }, 4000);
  }

  function closeGuide(markSessionSeen) {
    if (markSessionSeen) {
      try {
        localStorage.setItem(SEEN_KEY, '1');
        sessionStorage.setItem(SESSION_KEY, '1');
      } catch (e) {}
    }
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

  function handleSkipChoice(choice) {
    try {
      localStorage.setItem(SEEN_KEY, '1');
      sessionStorage.setItem(SESSION_KEY, '1');
      if (choice === 'never') {
        localStorage.setItem(NEVER_KEY, '1');
      } else {
        localStorage.removeItem(NEVER_KEY);
      }
    } catch (e) {}

    closeGuide(true);
    showSubtitleAndPulse('遇到不明白的功能，可随时点击右上角「? 帮助」自动识别当前页面获取指引');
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
    var pad = 8;
    var vw = window.innerWidth || 1440;
    var vh = window.innerHeight || 900;
    var isNavTarget = !!target.closest('#floating-nav');
    var navSafeTop = isNavTarget ? 4 : 80;

    var sTop = Math.max(navSafeTop, rect.top - pad);
    var sBottom = Math.min(vh - 8, rect.bottom + pad);
    var sLeft = Math.max(6, rect.left - pad);
    var sRight = Math.min(vw - 6, rect.right + pad);
    var sWidth = Math.max(24, sRight - sLeft);
    var sHeight = Math.max(24, sBottom - sTop);

    var baseR = parseFloat(window.getComputedStyle(target).borderTopLeftRadius) || 0;
    var minHalf = Math.min(rect.width, rect.height) / 2;
    var spotRadius = (minHalf > 0 && baseR >= minHalf - 2)
      ? '999px'
      : ((baseR > 0 ? Math.round(baseR + pad) : 20) + 'px');

    state.spotlight.style.opacity = '1';
    state.spotlight.style.top = sTop + 'px';
    state.spotlight.style.left = sLeft + 'px';
    state.spotlight.style.width = sWidth + 'px';
    state.spotlight.style.height = sHeight + 'px';
    state.spotlight.style.borderRadius = spotRadius;

    /* 计算导览卡最佳停靠方位，并自动避让 .metric-pod / .kpi-card 核心数字卡 */
    var cw = state.card.offsetWidth || 416;
    var ch = state.card.offsetHeight || 226;
    var gap = 14;
    var cardMinTop = isNavTarget ? 16 : 84;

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
      return {
        top: Math.round(Math.min(Math.max(cardMinTop, t), Math.max(cardMinTop, vh - ch - 14))),
        left: Math.round(Math.min(Math.max(14, l), Math.max(14, vw - cw - 14)))
      };
    }

    var centerX = Math.round((vw - cw) / 2);
    var rightX = vw - cw - 16;
    var targetCenterX = Math.round(sLeft + (sWidth - cw) / 2);
    var targetCenterY = Math.round(sTop + (sHeight - ch) / 2);
    var bottomEdgeY = vh - ch - 14;
    var candidates = [];

    if (step.preferDock === 'right') {
      candidates.push(clampPos(targetCenterY, sLeft + sWidth + gap));
    }
    /* 目标上下左右全组合候选位 */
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

    /* 基于 protectedBoxes 整体包围盒的无碰撞候选位 */
    if (hasProtected) {
      candidates.push(clampPos(pMaxY + gap, sLeft));
      candidates.push(clampPos(pMaxY + gap, 16));
      candidates.push(clampPos(pMaxY + gap, centerX));
      candidates.push(clampPos(pMaxY + gap, rightX));
      candidates.push(clampPos(pMinY - ch - gap, sLeft));
      candidates.push(clampPos(pMinY - ch - gap, 16));
      candidates.push(clampPos(pMinY - ch - gap, centerX));
      candidates.push(clampPos(pMinY - ch - gap, rightX));
      candidates.push(clampPos(sTop, pMinX - cw - gap));
      candidates.push(clampPos(sTop, pMaxX + gap));
    }

    /* 视口底缘与顶部安全区兜底（左/中/右） */
    if (step.fallbackAlign === 'left') {
      candidates.push(clampPos(bottomEdgeY, Math.max(16, sLeft + 14)));
      candidates.push(clampPos(bottomEdgeY, 16));
      candidates.push(clampPos(bottomEdgeY, centerX));
      candidates.push(clampPos(bottomEdgeY, rightX));
    } else {
      candidates.push(clampPos(bottomEdgeY, rightX));
      candidates.push(clampPos(bottomEdgeY, centerX));
      candidates.push(clampPos(bottomEdgeY, 16));
    }
    candidates.push(clampPos(cardMinTop, 16));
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
    var vw = window.innerWidth || 1440;
    var vh = window.innerHeight || 900;
    var cw = (state.card && state.card.offsetWidth) || 416;
    var ch = (state.card && state.card.offsetHeight) || 230;
    var navSafe = 84;
    var pad = 8;
    var gap = 14;
    var curScroll = window.pageYOffset || document.documentElement.scrollTop || 0;

    var canSide = ((vw - (rect.right + pad)) >= cw + gap + 14)
      || ((rect.left - pad) >= cw + gap + 14);
    var delta = 0;

    if (rect.height > vh - navSafe - 36) {
      if (rect.top < navSafe - 4 || rect.top > navSafe + 36) {
        delta = rect.top - navSafe;
      }
    } else if (!canSide) {
      var needBottom = ch + gap + 20;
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
    } else if (rect.top - pad < navSafe || rect.bottom + pad > vh - 28) {
      var idealTop = Math.max(navSafe + pad, Math.round((vh + navSafe - rect.height) / 2));
      delta = rect.top - idealTop;
    }

    var targetScroll = Math.max(0, Math.round(curScroll + delta));
    if (Math.abs(targetScroll - curScroll) > 4) {
      var prevBehavior = document.documentElement.style.scrollBehavior;
      document.documentElement.style.scrollBehavior = 'auto';
      window.scrollTo(0, targetScroll);
      document.documentElement.style.scrollBehavior = prevBehavior;
    }
    callback();
  }

  function renderCard() {
    if (!state.card || !state.spec) { return; }
    var steps = state.spec.steps;
    var total = steps.length;
    var step = steps[state.index];

    var html = '<div class="guide-top">'
      + '<span class="guide-page-pill">✦ 已识别：' + esc(state.spec.pageLabel) + '</span>'
      + '<div class="guide-top-right">'
      + '<button type="button" class="guide-mode-switch" data-guide-act="toggle-mode">'
      + (state.overviewMode ? '分步聚光灯' : '本页速览')
      + '</button>'
      + '<button type="button" class="guide-close-x" data-guide-act="close" aria-label="关闭帮助">×</button>'
      + '</div></div>';

    if (state.overviewMode) {
      html += '<h3 class="guide-title">' + esc(state.spec.pageLabel) + ' · 功能速览</h3>'
        + '<p class="guide-desc">点击任意条目可直接聚光灯定位到对应功能区域：</p>'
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
      + '<button type="button" class="guide-skip-trigger" data-skip-mode="next">跳过引导</button>'
      + '<button type="button" class="guide-skip-muted" data-skip-mode="never" title="以后登录不再自动弹出，仍可点击右上角帮助查看">不再自动提醒</button>'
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
      html += '<button type="button" class="btn btn-sm btn-primary" data-guide-act="done">完成体验</button>';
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

    var skipChoice = e.target.closest('[data-skip-mode]');
    if (skipChoice) {
      handleSkipChoice(skipChoice.dataset.skipMode);
      return;
    }

    var actEl = e.target.closest('[data-guide-act]');
    if (!actEl) { return; }
    var act = actEl.dataset.guideAct;

    if (act === 'close') {
      closeGuide(true);
    } else if (act === 'done') {
      closeGuide(true);
      showSubtitleAndPulse('已完成当前页面指引，切换页面后点击右上角「? 帮助」可查看该页专属介绍');
    } else if (act === 'toggle-mode') {
      state.overviewMode = !state.overviewMode;
      renderCard();
    } else if (act === 'prev') {
      if (state.index > 0) { state.index--; renderCard(); }
    } else if (act === 'next') {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (act === 'try-link') {
      try {
        localStorage.setItem(SEEN_KEY, '1');
        sessionStorage.setItem(SESSION_KEY, '1');
      } catch (err) {}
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
      closeGuide(true);
    } else if (e.key === 'ArrowRight' && !state.overviewMode) {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (e.key === 'ArrowLeft' && !state.overviewMode) {
      if (state.index > 0) { state.index--; renderCard(); }
    }
  }

  function openGuide(startOverview) {
    if (state.open) { closeGuide(false); }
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
      closeGuide(true);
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

  /* -------------------------------------------- 新号 / 新登录会话自动引导 -- */

  if (endpoint === 'index') {
    var mutedForever = false;
    var seenBefore = false;
    var seenThisLogin = false;
    try {
      mutedForever = localStorage.getItem(NEVER_KEY) === '1';
      seenBefore = localStorage.getItem(SEEN_KEY) === '1';
      seenThisLogin = sessionStorage.getItem(SESSION_KEY) === '1';
    } catch (e) {}

    if (!mutedForever && !seenBefore && !seenThisLogin) {
      setTimeout(function () {
        if (!state.open) { openGuide(false); }
      }, 420);
    }
  }
})();
