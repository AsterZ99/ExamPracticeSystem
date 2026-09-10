export type ChangeKind = 'feature' | 'improvement' | 'fix'

export interface ChangelogEntry {
  version: string
  date: string
  title: string
  kind: ChangeKind
  summary: string
  changes: string[]
}

export const changelog: ChangelogEntry[] = [
  {
    version: '2026.09.10',
    date: '2026-09-10',
    title: '主题适配与考试体验优化',
    kind: 'improvement',
    summary: '补齐近期页面的三种主题适配，并增强考试过程中的状态恢复能力。',
    changes: [
      '历史答题、考试答题、组卷和学情分析页面统一使用主题变量。',
      '考试答案在提交前自动暂存，认证恢复后可以继续交卷。',
      '登录认证增加刷新 token，减少长时间考试过程中登录状态失效。',
    ],
  },
  {
    version: '2026.09.09',
    date: '2026-09-09',
    title: '自动组卷与历史统计',
    kind: 'feature',
    summary: '自动按照题型分值组卷，历史考试和练习统计不再随实体删除而丢失。',
    changes: [
      '自动组卷只需设置题型和每题分值，系统自动计算题量并保证总分 100 分。',
      '考试、练习、题库、题目和用户快照用于恢复历史成绩与学情统计。',
      '题目分值统一由试卷配置决定，考试界面显示实际试卷分值。',
    ],
  },
  {
    version: '2026.09.03',
    date: '2026-09-03',
    title: '考试会话安全加固',
    kind: 'fix',
    summary: '服务端冻结考试题目和评分依据，避免刷新、篡改或超时请求影响成绩。',
    changes: [
      '开始考试时创建服务端会话，固定题目、答案、解析、分值和截止时间。',
      '提交时校验会话归属、题目顺序、重复提交和服务端截止时间。',
      '练习记录由服务端重新判分，排行榜和错题数据不再信任客户端统计。',
    ],
  },
  {
    version: '2026.05.28',
    date: '2026-05-28',
    title: '通知与知识补充闭环',
    kind: 'feature',
    summary: '管理员可以发布公告并审批知识补充，用户能收到处理结果。',
    changes: [
      '新增站内通知、系统公告和未读提醒。',
      '知识补充审批结果会通知提交用户。',
      '题库支持管理员定义显示顺序和默认题库。',
    ],
  },
]
