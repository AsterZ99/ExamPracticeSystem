import { describe, expect, it } from 'vitest'
import { answerValues, formatAnswerLines } from './answers'

describe('answers 解析（单选答案含分隔符）', () => {
  it('整串等于某个选项文本时不拆分（含中文逗号）', () => {
    const options = ['北京，上海', '广州', '深圳']
    expect(answerValues('北京，上海', options)).toEqual(['北京，上海'])
    expect(formatAnswerLines('北京，上海', options, 'single')).toEqual(['A. 北京，上海'])
  })

  it('整串等于选项文本时保留顿号/英文逗号', () => {
    expect(formatAnswerLines('甲、乙、丙', ['甲、乙、丙', '丁'], 'single')).toEqual(['A. 甲、乙、丙'])
    expect(formatAnswerLines('a,b', ['a,b', 'c'], 'single')).toEqual(['A. a,b'])
  })

  it('真多选仍按分隔符拆分', () => {
    expect(formatAnswerLines('["甲","乙"]', ['甲', '乙', '丙'], 'multiple')).toEqual(['A. 甲', 'B. 乙'])
    expect(formatAnswerLines('甲,乙', ['甲', '乙', '丙'], 'multiple')).toEqual(['A. 甲', 'B. 乙'])
  })

  it('普通单选（无逗号）不受影响', () => {
    expect(formatAnswerLines('北京', ['北京', '上海'], 'single')).toEqual(['A. 北京'])
  })
})
