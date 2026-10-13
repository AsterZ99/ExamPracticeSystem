export interface User {
  id: number
  username: string
  role: string
  must_change_password: boolean
  create_time: string
}

export interface Question {
  id: number
  type: string
  content: string
  options: string[] | null
  answer: string
  explanation: string | null
  /** 解析来源：'ai'（AI 生成）| 'human' | null（历史数据）。 */
  explanation_origin?: string | null
  tags: string[]
  bank_id: number | null
}

export interface ExamQuestion extends Question {
  score: number
}

export interface QuestionBank {
  id: number
  name: string
  description: string
  source_config: Record<string, unknown> | null
  sort_order: number
  is_default: boolean
  create_time: string
}

export interface AnalysisQuestion {
  question_id: number
  content: string
  type: string
  total_attempts: number
  correct_count?: number
  correct_rate: number
  wrong_count: number
  unique_users_wrong: number
}

export interface AnalysisDashboard {
  total_questions_attempted: number
  exam_attempts: number
  practice_items: number
  total_users_active: number
  overall_correct_rate: number
  type_accuracy: { type: string; label: string; total: number; correct: number; correct_rate: number }[]
  worst_questions: AnalysisQuestion[]
  most_wrong_questions: AnalysisQuestion[]
}

export interface ExamSection {
  id: number
  exam_id: number
  question_type: string
  question_count: number
  score_per_question: number
}

export interface Exam {
  id: number
  name: string
  duration_minutes: number
  creator_id: number | null
  creator_name: string | null
  visibility: string
  shuffle_options: boolean
  auto_compose: boolean
  bank_id: number | null
  create_time: string
  sections: ExamSection[]
}

export interface Attempt {
  id: number
  user_id: number | null
  exam_id: number | null
  score: number
  timestamp: string
}

export interface QuestionDetail {
  question_id: number
  content: string
  type: string
  options: string[] | null
  score: number
  max_score: number
  user_answer: string
  correct_answer: string
  correct: boolean
  explanation: string | null
  /** 解析来源（来自不可变快照）。 */
  explanation_origin?: string | null
}

export interface AttemptDetail {
  attempt_id: number
  exam_id: number | null
  exam_name: string
  user_id: number | null
  score: number
  total: number
  timestamp: string
  details: QuestionDetail[]
}

export interface Ranking {
  rank: number
  username: string
  value: number
  detail?: string
  suffix: string
}

export interface NotificationFeedItem {
  id: number
  kind: 'notification' | 'announcement'
  type: string
  title: string
  content: string
  level: 'info' | 'success' | 'warning' | 'danger' | null
  related_type?: string | null
  related_id?: number | null
  link?: string | null
  created_at: string
  read: boolean
}

export interface NotificationFeed {
  items: NotificationFeedItem[]
  unread_count: number
}

export interface FeedbackComment {
  id: number
  feedback_id: number
  user_id: number | null
  username: string
  content: string
  created_at: string
}

export interface FeedbackItem {
  id: number
  user_id: number | null
  username: string
  type: 'bug' | 'feature'
  title: string
  description: string
  expected_behavior: string | null
  actual_behavior: string | null
  steps_to_reproduce: string | null
  severity: 'low' | 'medium' | 'high' | 'critical'
  status: 'pending' | 'in_progress' | 'resolved' | 'rejected'
  admin_reply: string | null
  reviewed_by: number | null
  reviewed_at: string | null
  created_at: string
  updated_at: string
  comment_count: number
}

export interface FeedbackDetail extends FeedbackItem {
  comments: FeedbackComment[]
}
