import { CalendarDotsIcon, CalendarPlusIcon, ClockIcon, EnvelopeIcon, FileMagnifyingGlassIcon, FilesIcon,
  FolderOpenIcon, GridFourIcon, RowsIcon, ScanIcon, TableIcon, ColumnsIcon, CalendarBlankIcon } from '@phosphor-icons/react'
export const tools = {
  shift_deadline: {title:'Move a deadline', hint:'Add or subtract weekdays', server:'Dates', Icon:CalendarPlusIcon},
  count_weekdays: {title:'Count weekdays', hint:'Include both dates', server:'Dates', Icon:CalendarDotsIcon},
  find_passages: {title:'Find passages', hint:'Quote text with line numbers', server:'Documents', Icon:FileMagnifyingGlassIcon},
  summarize_csv: {title:'Profile a CSV', hint:'Totals and missing values', server:'Documents', Icon:TableIcon},
  profile_sheet: {title:'Profile a sheet', hint:'Check totals, blanks and ranges', server:'Spreadsheets', Icon:GridFourIcon},
  group_sheet: {title:'Group and total', hint:'Sum one column by another', server:'Spreadsheets', Icon:RowsIcon},
  compare_sheets: {title:'Compare sheets', hint:'Match rows and explain changes', server:'Spreadsheets', Icon:ColumnsIcon},
  compare_documents: {title:'Compare documents', hint:'Find edits with exact line numbers', server:'Documents', Icon:FilesIcon},
  read_scan: {title:'Read a scan', hint:'Review text and tables with Vision', server:'Documents', Icon:ScanIcon},
  find_project_passages: {title:'Search selected files', hint:'Find evidence across documents', server:'Documents', Icon:FolderOpenIcon},
  overlap_hours: {title:'Compare time zones', hint:'Find shared working hours', server:'Dates', Icon:ClockIcon},
  calendar_gaps: {title:'Find calendar gaps', hint:'Use an exported .ics file', server:'Dates', Icon:CalendarBlankIcon},
  mail_summary: {title:'Read a saved email', hint:'Open an .eml without inbox access', server:'Documents', Icon:EnvelopeIcon},
}
export type Tool = keyof typeof tools
