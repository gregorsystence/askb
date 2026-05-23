import { DocumentFormRenderer } from '../../features/document-forms/DocumentFormRenderer'
import { resolveDocumentFormModule } from '../../features/document-forms/registry'

export function resolveReclassifyFormComponent(documentTypeCode) {
  return function ReclassifyFormWrapper(props) {
    const mod = resolveDocumentFormModule(documentTypeCode)
    return <DocumentFormRenderer module={mod} {...props} />
  }
}

export { resolveDocumentFormModule, DocumentFormRenderer }
