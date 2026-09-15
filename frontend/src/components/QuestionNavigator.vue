<template>
  <section class="question-navigator" aria-label="题目导航">
    <div v-if="showFilters" class="navigator-toolbar">
      <label class="jump-control">
        <span>跳转题号</span>
        <input
          v-model="jumpValue"
          type="number"
          min="1"
          :max="items.length || 1"
          inputmode="numeric"
          placeholder="题号"
          @keydown.enter.prevent="jumpTo"
        >
      </label>
      <label class="filter-control">
        <span>筛选</span>
        <select :value="localFilter" @change="changeFilter">
          <option value="all">全部题目</option>
          <option value="unanswered">未答题</option>
          <option value="marked">已标记</option>
        </select>
      </label>
    </div>

    <div
      ref="viewportRef"
      class="navigator-viewport"
      :style="{ maxHeight: maxHeightCss }"
      @scroll="onScroll"
    >
      <template v-if="filteredItems.length">
        <div v-if="isVirtual" class="virtual-spacer" :style="{ height: `${virtualTotalHeight}px` }">
          <div class="virtual-window" :style="{ transform: `translateY(${virtualOffset}px)` }">
            <div
              v-for="(row, rowIndex) in visibleRows"
              :key="`virtual-${virtualStartRow + rowIndex}`"
              class="navigator-row"
              :class="{ 'virtual-group-row': row.kind === 'header' }"
              :style="rowStyle"
            >
              <div v-if="row.kind === 'header'" class="navigator-group-title">{{ row.label }}（{{ row.count }}题）</div>
              <NavigatorCell
                v-else
                v-for="item in row.items"
                :key="item.id"
                :item="item"
                :current-index="currentIndex"
                :show-type-badge="showTypeBadge"
                @select="selectItem"
              />
            </div>
          </div>
        </div>

        <template v-else>
          <div v-for="group in groups" :key="group.key" class="navigator-group">
            <div v-if="group.label" class="navigator-group-title">{{ group.label }}（{{ group.count }}题）</div>
            <div v-for="(row, rowIndex) in group.rows" :key="`${group.key}-${rowIndex}`" class="navigator-row" :style="rowStyle">
              <NavigatorCell
                v-for="item in row"
                :key="item.id"
                :item="item"
                :current-index="currentIndex"
                :show-type-badge="showTypeBadge"
                @select="selectItem"
              />
            </div>
          </div>
        </template>
      </template>
      <div v-else class="navigator-empty">暂无符合条件的题目</div>
    </div>

    <div class="navigator-summary" aria-live="polite">
      共 {{ items.length }} 题<span v-if="filteredItems.length !== items.length">，当前显示 {{ filteredItems.length }} 题</span>
    </div>
    <div class="navigator-legend" aria-label="导航状态说明">
      <span><i class="legend-dot current-dot" />当前</span>
      <template v-if="hasAnswerStates">
        <span><i class="legend-dot answered-dot" />已答</span>
        <span><i class="legend-dot unanswered-dot" />未答</span>
      </template>
      <template v-if="hasResultStates">
        <span><i class="legend-dot correct-dot" />正确</span>
        <span><i class="legend-dot wrong-dot" />错误</span>
      </template>
      <span v-if="hasMarked"><i class="legend-dot marked-dot" />已标记</span>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, nextTick, onBeforeUnmount, onMounted, ref, watch, type PropType } from 'vue'

export type NavigatorFilter = 'all' | 'unanswered' | 'marked'

export interface NavigatorItem {
  id: number | string
  index: number
  type?: string
  state?: string
  marked?: boolean
}

const props = withDefaults(defineProps<{
  items: NavigatorItem[]
  currentIndex: number
  groupByType?: boolean
  virtualThreshold?: number
  showTypeBadge?: boolean
  filter?: NavigatorFilter
  showFilters?: boolean
  maxHeight?: number | string
}>(), {
  groupByType: true,
  virtualThreshold: 300,
  showTypeBadge: true,
  filter: 'all',
  showFilters: true,
  maxHeight: 360,
})

const emit = defineEmits<{
  (event: 'select', index: number): void
  (event: 'jump', index: number): void
  (event: 'filter-change', filter: NavigatorFilter): void
}>()

const CELL_MIN_WIDTH = 48
const ROW_HEIGHT = 38
const OVERSCAN_ROWS = 4
const TYPE_ORDER = ['single', 'multiple', 'judge', 'fill', 'essay']
const TYPE_LABELS: Record<string, string> = { single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题' }
const TYPE_SHORT_LABELS: Record<string, string> = { single: '单', multiple: '多', judge: '判', fill: '填', essay: '简' }

const viewportRef = ref<HTMLElement | null>(null)
const viewportWidth = ref(320)
const viewportHeight = ref(360)
const scrollTop = ref(0)
const jumpValue = ref('')
const localFilter = ref<NavigatorFilter>(props.filter)
let resizeObserver: ResizeObserver | null = null

const maxHeightCss = computed(() => typeof props.maxHeight === 'number' ? `${props.maxHeight}px` : props.maxHeight)
const normalizedItems = computed(() => props.items)
const filteredItems = computed(() => {
  const source = normalizedItems.value
  if (localFilter.value === 'marked') return source.filter((item) => item.marked === true)
  if (localFilter.value === 'unanswered') return source.filter((item) => item.state === 'unanswered' || !item.state)
  return source
})
const columnCount = computed(() => Math.max(1, Math.floor((Math.max(viewportWidth.value - 16, CELL_MIN_WIDTH) + 4) / (CELL_MIN_WIDTH + 4))))
const rows = computed(() => {
  const result: NavigatorItem[][] = []
  for (let i = 0; i < filteredItems.value.length; i += columnCount.value) {
    result.push(filteredItems.value.slice(i, i + columnCount.value))
  }
  return result
})
const groups = computed(() => {
  if (!props.groupByType) return [{ key: 'all', label: '', count: filteredItems.value.length, rows: rows.value }]
  const groupsByType = new Map<string, NavigatorItem[]>()
  for (const item of filteredItems.value) {
    const key = item.type || 'other'
    const group = groupsByType.get(key)
    if (group) group.push(item)
    else groupsByType.set(key, [item])
  }
  const orderedKeys = [...TYPE_ORDER, ...[...groupsByType.keys()].filter((key) => !TYPE_ORDER.includes(key))]
  return orderedKeys
    .filter((key) => groupsByType.has(key))
    .map((key) => {
      const groupItems = groupsByType.get(key) || []
      const groupRows: NavigatorItem[][] = []
      for (let i = 0; i < groupItems.length; i += columnCount.value) groupRows.push(groupItems.slice(i, i + columnCount.value))
      return { key, label: TYPE_LABELS[key] || key, count: groupItems.length, rows: groupRows }
    })
})
type NavigatorRow =
  | { kind: 'header'; key: string; label: string; count: number }
  | { kind: 'items'; key: string; items: NavigatorItem[] }
const navigatorRows = computed<NavigatorRow[]>(() => {
  if (!props.groupByType) {
    return rows.value.map((items, index) => ({ kind: 'items', key: `all-${index}`, items }))
  }
  const result: NavigatorRow[] = []
  for (const group of groups.value) {
    if (group.label) result.push({ kind: 'header', key: `${group.key}-header`, label: group.label, count: group.count })
    group.rows.forEach((items, index) => result.push({ kind: 'items', key: `${group.key}-${index}`, items }))
  }
  return result
})
const isVirtual = computed(() => filteredItems.value.length > props.virtualThreshold)
const virtualStartRow = computed(() => Math.max(0, Math.floor(scrollTop.value / ROW_HEIGHT) - OVERSCAN_ROWS))
const virtualVisibleRows = computed(() => Math.ceil(Math.max(viewportHeight.value, ROW_HEIGHT) / ROW_HEIGHT) + OVERSCAN_ROWS * 2)
const visibleRows = computed(() => navigatorRows.value.slice(virtualStartRow.value, virtualStartRow.value + virtualVisibleRows.value))
const virtualOffset = computed(() => virtualStartRow.value * ROW_HEIGHT)
const virtualTotalHeight = computed(() => navigatorRows.value.length * ROW_HEIGHT)
const rowStyle = computed(() => ({ gridTemplateColumns: `repeat(${columnCount.value}, minmax(0, 1fr))` }))
const hasAnswerStates = computed(() => normalizedItems.value.some((item) => item.state === 'answered' || item.state === 'unanswered' || !item.state))
const hasResultStates = computed(() => normalizedItems.value.some((item) => item.state === 'correct' || item.state === 'wrong'))
const hasMarked = computed(() => normalizedItems.value.some((item) => item.marked === true))

const NavigatorCell = defineComponent({
  name: 'NavigatorCell',
  props: {
    item: { type: Object as PropType<NavigatorItem>, required: true },
    currentIndex: { type: Number, required: true },
    showTypeBadge: { type: Boolean, required: true },
  },
  emits: ['select'],
  setup(cellProps, { emit: cellEmit }) {
    const stateLabel = (state?: string) => ({ answered: '已答', unanswered: '未答', correct: '正确', wrong: '错误' }[state || ''] || '')
    const shortType = (type?: string) => TYPE_SHORT_LABELS[type || ''] || ''
    const onSelect = () => cellEmit('select', cellProps.item.index)
    const onKeydown = (event: KeyboardEvent) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault()
        onSelect()
      }
    }
    return () => h('button', {
      type: 'button',
      class: [
        'navigator-cell',
        cellProps.item.index === cellProps.currentIndex ? 'is-current' : '',
        cellProps.item.state ? `state-${cellProps.item.state}` : 'state-unanswered',
        cellProps.item.marked ? 'is-marked' : '',
      ],
      title: `第 ${cellProps.item.index + 1} 题${cellProps.item.type ? ` · ${TYPE_LABELS[cellProps.item.type] || cellProps.item.type}` : ''}${cellProps.item.marked ? ' · 已标记' : ''}`,
      'aria-label': `第 ${cellProps.item.index + 1} 题${stateLabel(cellProps.item.state) ? `，${stateLabel(cellProps.item.state)}` : ''}${cellProps.item.marked ? '，已标记' : ''}`,
      onClick: onSelect,
      onKeydown,
    }, [
      h('span', { class: 'navigator-number' }, String(cellProps.item.index + 1)),
      cellProps.showTypeBadge && cellProps.item.index + 1 < 1000
        ? h('span', { class: `navigator-type type-${cellProps.item.type || 'other'}`, 'aria-hidden': 'true' }, shortType(cellProps.item.type))
        : null,
      cellProps.item.marked ? h('span', { class: 'navigator-marked', 'aria-hidden': 'true' }, '•') : null,
    ])
  },
})

function selectItem(index: number) {
  emit('select', index)
}

function changeFilter(event: Event) {
  const value = (event.target as HTMLSelectElement).value as NavigatorFilter
  localFilter.value = value
  emit('filter-change', value)
  void nextTick(() => scrollToIndex(props.currentIndex))
}

function jumpTo() {
  const number = Number.parseInt(jumpValue.value, 10)
  if (!Number.isInteger(number) || number < 1 || number > props.items.length) return
  const item = normalizedItems.value.find((candidate) => candidate.index + 1 === number)
  if (!item) return
  emit('jump', item.index)
  emit('select', item.index)
  jumpValue.value = ''
  void nextTick(() => scrollToIndex(item.index))
}

function scrollToIndex(index: number) {
  const row = navigatorRows.value.findIndex((candidate) => candidate.kind === 'items' && candidate.items.some((item) => item.index === index))
  if (row < 0 || !viewportRef.value) return
  const top = row * ROW_HEIGHT
  const bottom = top + ROW_HEIGHT
  const visibleTop = viewportRef.value.scrollTop
  const visibleBottom = visibleTop + viewportRef.value.clientHeight
  if (top < visibleTop) viewportRef.value.scrollTop = top
  else if (bottom > visibleBottom) viewportRef.value.scrollTop = bottom - viewportRef.value.clientHeight
}

function onScroll(event: Event) {
  const element = event.currentTarget as HTMLElement
  scrollTop.value = element.scrollTop
}

watch(() => props.filter, (value) => { localFilter.value = value })
watch(() => props.currentIndex, (index) => { void nextTick(() => scrollToIndex(index)) })
watch(() => filteredItems.value.length, () => { void nextTick(() => scrollToIndex(props.currentIndex)) })

onMounted(() => {
  if (!viewportRef.value) return
  viewportWidth.value = viewportRef.value.clientWidth
  viewportHeight.value = viewportRef.value.clientHeight
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver((entries) => {
      const entry = entries[0]
      if (!entry) return
      viewportWidth.value = entry.contentRect.width
      viewportHeight.value = entry.contentRect.height
    })
    resizeObserver.observe(viewportRef.value)
  }
  void nextTick(() => scrollToIndex(props.currentIndex))
})

onBeforeUnmount(() => resizeObserver?.disconnect())
</script>

<style>
.question-navigator { min-width: 0; width: 100%; }
.navigator-toolbar { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 0 10px; }
.jump-control, .filter-control { display: inline-flex; align-items: center; gap: 5px; color: var(--el-text-color-secondary); font-size: 12px; }
.jump-control input, .filter-control select { box-sizing: border-box; height: 28px; border: 1px solid var(--el-border-color); border-radius: 4px; background: var(--el-bg-color); color: var(--el-text-color-primary); padding: 0 7px; font-size: 12px; }
.jump-control input { width: 68px; }
.filter-control select { min-width: 94px; }
.navigator-viewport { box-sizing: border-box; width: 100%; min-height: 54px; overflow-y: auto; overflow-x: hidden; padding: 2px 2px 6px; scrollbar-gutter: stable; }
.navigator-group { margin-bottom: 0; }
.navigator-group-title { box-sizing: border-box; height: 34px; color: var(--el-text-color-secondary); font-size: 12px; font-weight: 600; line-height: 34px; }
.navigator-row { display: grid; gap: 4px; height: 34px; margin-bottom: 4px; }
.virtual-group-row { display: block; box-sizing: border-box; }
.virtual-spacer { position: relative; width: 100%; }
.virtual-window { position: absolute; inset: 0 0 auto; width: 100%; }
.navigator-cell { position: relative; display: flex; align-items: center; justify-content: center; gap: 3px; box-sizing: border-box; min-width: 48px; height: 34px; padding: 0 4px; border: 2px solid transparent; border-radius: 6px; background: var(--el-fill-color-light); color: var(--el-text-color-regular); cursor: pointer; font: inherit; font-size: 12px; line-height: 1; overflow: hidden; white-space: nowrap; transition: border-color .12s, background-color .12s, color .12s; }
.navigator-cell:hover { border-color: var(--el-color-primary-light-5); }
.navigator-cell:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 1px; }
.navigator-cell.is-current { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.navigator-cell.state-answered { background: var(--el-fill-color); color: var(--el-text-color-regular); }
.navigator-cell.state-correct { border-color: var(--el-color-success); background: var(--el-color-success-light-9); color: var(--el-color-success); }
.navigator-cell.state-wrong { border-color: var(--el-color-danger); background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.navigator-cell.is-marked { box-shadow: inset 0 -3px 0 var(--el-color-warning); }
.navigator-number { min-width: 1.2em; font-weight: 700; font-variant-numeric: tabular-nums; }
.navigator-type { flex: 0 0 auto; font-size: 10px; opacity: .78; }
.navigator-marked { position: absolute; top: 1px; right: 4px; color: var(--el-color-warning); font-size: 15px; line-height: 10px; }
.navigator-empty { padding: 18px 8px; color: var(--el-text-color-secondary); text-align: center; font-size: 12px; }
.navigator-summary { padding-top: 3px; color: var(--el-text-color-secondary); font-size: 11px; text-align: right; }
.navigator-legend { display: flex; flex-wrap: wrap; gap: 8px 12px; padding-top: 6px; color: var(--el-text-color-secondary); font-size: 11px; }
.navigator-legend span { white-space: nowrap; }
.legend-dot { display: inline-block; width: 9px; height: 9px; margin-right: 3px; border: 1px solid transparent; border-radius: 2px; vertical-align: -1px; }
.current-dot { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.answered-dot { background: var(--el-fill-color); }
.unanswered-dot { background: var(--el-fill-color-light); }
.correct-dot { background: var(--el-color-success-light-9); border-color: var(--el-color-success); }
.wrong-dot { background: var(--el-color-danger-light-9); border-color: var(--el-color-danger); }
.marked-dot { background: var(--el-color-warning); }
@media (max-width: 767px) {
  .navigator-toolbar { gap: 6px; }
  .navigator-viewport { max-height: 280px !important; }
  .navigator-cell { min-width: 44px; }
}
</style>
