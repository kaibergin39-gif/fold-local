import { EnvelopeSimpleIcon, FileTextIcon, PencilLineIcon, ListChecksIcon, CalendarDotsIcon,
  TableIcon, TranslateIcon, ClipboardTextIcon } from '@phosphor-icons/react'

export const actionPrompt = {
  icon: ListChecksIcon, label: 'Action items',
  prompt: 'Extract action items from these notes. List each task with its owner and due date where specified.\n\n',
}

export const prompts = [
  { icon: EnvelopeSimpleIcon, label: 'Draft an email', prompt: 'Draft a concise, friendly email about ' },
  { icon: FileTextIcon, label: 'Summarize', prompt: 'Summarize the following in a short paragraph, then list the key points.\n\n' },
  { icon: PencilLineIcon, label: 'Rewrite', prompt: 'Rewrite this for clarity and a professional tone. Preserve the facts and my original meaning.\n\n' },
  actionPrompt,
  { icon: CalendarDotsIcon, label: 'Plan a meeting', prompt: 'Build a 30-minute agenda with time estimates and a clear outcome for each topic. The meeting is about ' },
  { icon: ClipboardTextIcon, label: 'Write a status update', prompt: 'Turn these notes into a short project update with progress, blockers and next steps.\n\n' },
  { icon: TableIcon, label: 'Compare options', prompt: 'Compare the following options in a table. Include tradeoffs and any unanswered questions.\n\n' },
  { icon: TranslateIcon, label: 'Translate', prompt: 'Translate the following text, preserving its formatting and tone. The target language is ' },
]
