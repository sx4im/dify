import type {
  MetadataFilteringVariableType,
  MetadataShape,
} from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { getOperators } from './condition-list/utils'
import MetadataPanel from './metadata-panel'

const MetadataTrigger = ({
  metadataFilteringConditions,
  metadataList = [],
  handleRemoveCondition,
  handleUpdateCondition,
  selectedDatasetsLoaded,
  ...restProps
}: MetadataShape) => {
  const { t } = useTranslation(['workflowModels'])

  useEffect(() => {
    if (selectedDatasetsLoaded) {
      const conditions = metadataFilteringConditions?.conditions || []
      conditions.forEach((condition) => {
        // First try to match by metadata_id for reliable reference
        const foundById =
          condition.metadata_id &&
          metadataList.find((metadata) => metadata.id === condition.metadata_id)
        if (foundById) return

        // The shared field list is intersected by name, but the saved
        // metadata_id belongs to whichever dataset came first. When that
        // dataset is removed or the selection is reordered, the same field
        // is still available under another dataset's ID, so rebind to it
        // instead of dropping the condition. Only keep it when the field
        // in the current selection still supports the saved operator.
        const foundByName = metadataList.find((metadata) => metadata.name === condition.name)
        const operators = getOperators(foundByName?.type as MetadataFilteringVariableType)
        if (foundByName && operators.includes(condition.comparison_operator)) {
          if (condition.metadata_id !== foundByName.id)
            handleUpdateCondition(condition.id, { ...condition, metadata_id: foundByName.id })
          return
        }

        handleRemoveCondition(condition.id)
      })
    }
  }, [
    metadataFilteringConditions,
    metadataList,
    handleRemoveCondition,
    handleUpdateCondition,
    selectedDatasetsLoaded,
  ])

  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button variant="secondary-accent" size="small">
            <span aria-hidden className="i-ri-filter-3-line size-3.5" />
            {t(($) => $['nodes.knowledgeRetrieval.metadata.panel.conditions'], {
              ns: 'workflowModels',
            })}
            <Badge size="xs">{metadataFilteringConditions?.conditions.length || 0}</Badge>
          </Button>
        }
      />
      <PopoverContent side="left" sideOffset={4} className="border-none bg-transparent shadow-none">
        <MetadataPanel
          metadataFilteringConditions={metadataFilteringConditions}
          metadataList={metadataList}
          handleRemoveCondition={handleRemoveCondition}
          handleUpdateCondition={handleUpdateCondition}
          {...restProps}
        />
      </PopoverContent>
    </Popover>
  )
}

export default MetadataTrigger
