/* ==========================================================================
   GCU Aura 智能页面感知与聚光灯交互导览引擎（100% 离线原生 JS）
   支持：
   1. 自动识别当前所在页面与用户角色，生成专属聚光灯步骤与功能速览
   2. 新账号首次登录 / 每次新登录会话自动引导（支持“下次登录再提示”与“此后不再提醒”）
   3. 跳过引导后弹出短暂悬浮字幕，并联动顶栏「? 帮助」按钮脉冲高亮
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

  var NEVER_KEY = 'gcu_guide_never_' + uid;
  var SESSION_KEY = 'gcu_guide_seen_' + uid + '_' + loginSeq;

  var helpBtn = document.getElementById('btn-page-help');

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
              title: '欢迎进入导师评审工作台',
              desc: '这里汇总本年度开放批次信息，可一键进入评审中心处理待评立项申请，或浏览全校申报项目。',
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
              title: '全校大创项目统筹中枢',
              desc: '在此快速直达全校数据看板、年度申报批次配置与在校生实名核验名册，右侧同步展示当前主开放批次。',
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
            title: uname + '，欢迎来到大创空间',
            desc: '主视觉舱展示当前开放批次与单项资助上限。你可以先下载标准申报书 Word 模板，或直接发起立项申报。',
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
      var statusTip = st === 'approved'
        ? '当前项目已正式立项，团队成员可在此登记阶段进度日志与经费支出，负责人可提交结题报告。'
        : (st === 'pending_review'
          ? '当前项目处于待评审状态，导师审批前负责人可点击右上角「撤回修改」无损退回草稿。'
          : '五步节点实时标出当前项目所处阶段，被退回或终止的节点也会醒目提示。');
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
            desc: '信息较多时可按「项目概览」「经费与进度」「评审与记录」聚焦查阅，无需刷新页面。',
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
            desc: '系统严格核算「已用经费 + 剩余预算 = 总预算」，超额支出会被精确到分拦截且不入库；结题归档后自动只读锁定。'
          },
          {
            selector: '.detail-aside',
            title: '团队协作与角色审批工作区',
            desc: '草稿/退回阶段负责人可输入 12 位学号邀请队友（含负责人上限 5 人）；导师评审、管理员终审与撤回操作也会按权限在此置顶。'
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
            desc: '支持「云端 API → 本机 Ollama → 内置政策规则库」自动无缝降级，密钥仅保存在本机数据库中，离线也能稳定运行。'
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
    skipMenuOpen: false,
    spec: null,
    index: 0,
    layer: null,
    spotlight: null,
    backdrop: null,
    card: null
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
      try { sessionStorage.setItem(SESSION_KEY, '1'); } catch (e) {}
    }
    state.open = false;
    state.skipMenuOpen = false;
    state.overviewMode = false;
    if (state.layer && state.layer.parentNode) {
      state.layer.remove();
    }
    state.layer = state.spotlight = state.backdrop = state.card = null;
    window.removeEventListener('resize', positionActiveStep);
    window.removeEventListener('scroll', positionActiveStep, true);
    document.removeEventListener('keydown', onKeyDown);
  }

  function handleSkipChoice(choice) {
    try {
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
    var navSafeTop = isNavTarget ? 4 : 88;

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

    /* 计算导览卡最佳停靠方位 */
    var cw = state.card.offsetWidth || 376;
    var ch = state.card.offsetHeight || 240;
    var gap = 14;
    var cardMinTop = isNavTarget ? 16 : 96;
    var top, left;

    var spaceBelow = vh - (sTop + sHeight);
    var spaceAbove = sTop - (isNavTarget ? 0 : 86);
    var spaceRight = vw - (sLeft + sWidth);
    var spaceLeft = sLeft;

    if (step.preferDock === 'right' && spaceRight >= cw + gap + 14) {
      top = Math.min(
        Math.max(cardMinTop, Math.round(sTop + (sHeight - ch) / 2)),
        vh - ch - 16
      );
      left = sLeft + sWidth + gap;
    } else if (spaceBelow >= ch + gap + 12) {
      top = sTop + sHeight + gap;
      left = Math.min(Math.max(14, sLeft), vw - cw - 14);
    } else if (spaceAbove >= ch + gap + 12) {
      top = sTop - ch - gap;
      left = Math.min(Math.max(14, sLeft), vw - cw - 14);
    } else if (spaceRight >= cw + gap + 14) {
      top = Math.min(Math.max(cardMinTop, sTop), vh - ch - 16);
      left = sLeft + sWidth + gap;
    } else if (spaceLeft >= cw + gap + 14) {
      top = Math.min(Math.max(cardMinTop, sTop), vh - ch - 16);
      left = sLeft - cw - gap;
    } else {
      top = Math.max(cardMinTop, vh - ch - 20);
      left = step.fallbackAlign === 'left'
        ? Math.max(16, Math.min(sLeft + 14, vw - cw - 16))
        : Math.max(14, vw - cw - 20);
    }

    state.card.style.top = Math.round(top) + 'px';
    state.card.style.left = Math.round(left) + 'px';
  }

  function ensureTargetInView(callback) {
    if (state.overviewMode) { callback(); return; }
    var step = state.spec.steps[state.index];
    var target = step && step.selector ? firstVisible(step.selector) : null;
    if (!target || target.closest('#floating-nav')) { callback(); return; }

    var rect = target.getBoundingClientRect();
    var vw = window.innerWidth || 1440;
    var vh = window.innerHeight || 900;
    var cw = (state.card && state.card.offsetWidth) || 376;
    var ch = (state.card && state.card.offsetHeight) || 245;
    var navSafe = 98;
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
      if (rect.top - pad < navSafe) {
        delta = (rect.top - pad) - navSafe;
      } else if (vh - (rect.bottom + pad) < needBottom) {
        var wantUp = needBottom - (vh - (rect.bottom + pad));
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

    if (state.skipMenuOpen) {
      html += '<div class="guide-skip-panel">'
        + '<div class="guide-skip-label">跳过引导偏好设置：</div>'
        + '<div class="guide-skip-choices">'
        + '<button type="button" class="guide-skip-choice" data-skip-mode="next">'
        + '<span>下次登录再提示</span><small>本次不再自动弹出</small>'
        + '</button>'
        + '<button type="button" class="guide-skip-choice" data-skip-mode="never">'
        + '<span>已熟悉，此后不再提醒</span><small>仍可手动点击帮助</small>'
        + '</button>'
        + '</div>'
        + '<button type="button" class="guide-skip-cancel" data-guide-act="cancel-skip">返回继续查看</button>'
        + '</div>';
    } else {
      html += '<div class="guide-foot">'
        + '<button type="button" class="guide-skip-trigger" data-guide-act="open-skip">跳过引导</button>'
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
    }

    state.card.innerHTML = html;
    ensureTargetInView(positionActiveStep);
  }

  function onCardClick(e) {
    var jump = e.target.closest('[data-guide-jump]');
    if (jump) {
      state.index = parseInt(jump.dataset.guideJump, 10) || 0;
      state.overviewMode = false;
      state.skipMenuOpen = false;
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
      state.skipMenuOpen = false;
      renderCard();
    } else if (act === 'open-skip') {
      state.skipMenuOpen = true;
      renderCard();
    } else if (act === 'cancel-skip') {
      state.skipMenuOpen = false;
      renderCard();
    } else if (act === 'prev') {
      if (state.index > 0) { state.index--; renderCard(); }
    } else if (act === 'next') {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (act === 'try-link') {
      try { sessionStorage.setItem(SESSION_KEY, '1'); } catch (err) {}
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
    } else if (e.key === 'ArrowRight' && !state.overviewMode && !state.skipMenuOpen) {
      if (state.index < state.spec.steps.length - 1) { state.index++; renderCard(); }
    } else if (e.key === 'ArrowLeft' && !state.overviewMode && !state.skipMenuOpen) {
      if (state.index > 0) { state.index--; renderCard(); }
    }
  }

  function openGuide(startOverview) {
    if (state.open) { closeGuide(false); }
    state.spec = getPageGuide();
    state.index = 0;
    state.overviewMode = !!startOverview;
    state.skipMenuOpen = false;
    state.open = true;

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
    card.setAttribute('aria-label', state.spec.pageLabel + '功能引导');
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
  }

  if (helpBtn) {
    helpBtn.addEventListener('click', function () {
      openGuide(false);
    });
  }

  /* -------------------------------------------- 新号 / 新登录会话自动引导 -- */

  if (endpoint === 'index') {
    var mutedForever = false;
    var seenThisLogin = false;
    try {
      mutedForever = localStorage.getItem(NEVER_KEY) === '1';
      seenThisLogin = sessionStorage.getItem(SESSION_KEY) === '1';
    } catch (e) {}

    if (!mutedForever && !seenThisLogin) {
      setTimeout(function () {
        if (!state.open) { openGuide(false); }
      }, 420);
    }
  }
})();
