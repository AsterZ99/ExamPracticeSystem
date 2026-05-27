import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

export type Theme = 'light' | 'dark' | 'eyecare'

export const useThemeStore = defineStore('theme', () => {
  const saved = localStorage.getItem('theme') as Theme | null
  const theme = ref<Theme>(saved && ['light', 'dark', 'eyecare'].includes(saved) ? saved : 'light')

  function apply() {
    const root = document.documentElement
    root.classList.remove('theme-light', 'theme-dark', 'theme-eyecare', 'dark')
    if (theme.value === 'dark') {
      root.classList.add('theme-dark', 'dark')
    } else if (theme.value === 'eyecare') {
      root.classList.add('theme-eyecare')
    } else {
      root.classList.add('theme-light')
    }
  }

  function setTheme(t: Theme) {
    theme.value = t
    localStorage.setItem('theme', t)
  }

  apply()
  watch(theme, apply)

  return { theme, setTheme }
})
