import { useLayoutEffect, useRef, useState } from 'react'
import '../styles/action-row.css'

const actionsSelector = 'a[href]:not([data-action-row-target]), button:not([data-action-row-target])'
const primaryAction = row => ['[data-row-primary]', '.om-action-link', '[data-record-details]', 'a[href]', 'button']
  .map(selector => [...row.querySelectorAll(selector)].find(action => !action.hasAttribute('data-action-row-target') && !action.closest('dialog'))).find(Boolean)

export default function ActionRow({ children, className = '', label, ...props }) {
  const rowRef = useRef(null)
  const actionRef = useRef(null)
  const [action, setAction] = useState(null)

  useLayoutEffect(() => {
    const row = rowRef.current
    const originalTabIndexes = new Map()
    function updateActions() {
      const actions = [...row.querySelectorAll(actionsSelector)].filter(item => !item.closest('dialog'))
      const functions = new Set(actions.map(item => item.matches('a') ? item.href : item))
      const single = functions.size === 1
      for (const item of actions) {
        const redundant = single && !item.closest('h2, h3') && !item.hasAttribute('data-row-keep-action')
        item.classList.toggle('row-redundant-action', redundant)
        const wrapper = item.parentElement
        if (wrapper !== row && wrapper.matches('p, .om-row-actions, .vs-row-actions')) {
          wrapper.classList.toggle('row-empty-actions', single && [...wrapper.children].every(child => child.classList.contains('row-redundant-action')) && ![...wrapper.childNodes].some(node => node.nodeType === 3 && node.textContent.trim()))
        }
      }
      const target = primaryAction(row)
      actionRef.current = target
      // The native, stretched control provides one keyboard stop for the main action.
      for (const item of actions) {
        if (!originalTabIndexes.has(item)) originalTabIndexes.set(item, item.getAttribute('tabindex'))
        const original = originalTabIndexes.get(item)
        if (item === target) item.setAttribute('tabindex', '-1')
        else if (original === null) item.removeAttribute('tabindex')
        else item.setAttribute('tabindex', original)
      }
      if (!target) { setAction(null); return }
      const title = row.querySelector('h2, h3')?.textContent.trim()
      const text = target.getAttribute('aria-label') || target.textContent.trim()
      const name = label || (title && !text.includes(title) ? `${text} — ${title}` : text) || 'Mở chức năng của dòng'
      const next = {
        name: `Mở dòng: ${name}`, kind: target.matches('a') ? 'link' : 'button',
        href: target.getAttribute('href'), target: target.getAttribute('target'), rel: target.getAttribute('rel'),
        disabled: target.disabled || target.getAttribute('aria-disabled') === 'true',
        expanded: target.getAttribute('aria-expanded'),
      }
      setAction(current => current && Object.keys(next).every(key => current[key] === next[key]) ? current : next)
    }
    updateActions()
    const observer = new MutationObserver(updateActions)
    observer.observe(row, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'aria-disabled', 'href', 'target', 'rel', 'aria-label', 'aria-expanded'] })
    return () => {
      observer.disconnect()
      for (const [item, original] of originalTabIndexes) {
        if (original === null) item.removeAttribute('tabindex')
        else item.setAttribute('tabindex', original)
      }
    }
  }, [children, label])

  function activate(event) {
    // Leave modified/middle link clicks to the browser (new tab, new window, etc.).
    if (event.defaultPrevented || (action.kind === 'link' && (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey))) return
    event.preventDefault()
    const target = actionRef.current
    if (target && !action.disabled) target.click()
  }
  const controlProps = action && {
    className: 'action-row-target', 'data-action-row-target': true,
    'aria-label': action.name, 'aria-expanded': action.expanded ?? undefined,
    onClick: activate,
  }
  return <article {...props} ref={rowRef} className={`${className} action-row`}>
    {action && (action.kind === 'link'
      ? <a {...controlProps} href={action.disabled ? undefined : action.href} target={action.target ?? undefined} rel={action.rel ?? undefined} aria-disabled={action.disabled || undefined} />
      : <button {...controlProps} type="button" disabled={action.disabled} />)}
    {children}
  </article>
}
