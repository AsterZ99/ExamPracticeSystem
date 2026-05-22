export interface User {
  id: number
  username: string
  role: string
  create_time: string
}

export interface Question {
  id: number
  type: string
  content: string
  options: string[] | null
  answer: string
  score: number
  tags: string[]
  difficulty: number
}

export interface QuestionBank {
  id: number
  name: string
  description: string
  create_time: string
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
  is_official: boolean
  bank_id: number | null
  create_time: string
  sections: ExamSection[]
}

export interface Attempt {
  id: number
  user_id: number
  exam_id: number
  score: number
  timestamp: string
}

export interface Ranking {
  rank: number
  user_id: number
  username: string
  score: number
  time?: string
  total_score?: number
  attempts?: number
}
