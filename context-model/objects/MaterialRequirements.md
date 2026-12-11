# MaterialRequirements

**Meaning.** One unit of demand for a material-plant: a quantity needed on a date. Demand comes in three types, and the type decides how it is treated.

**Key.** `requirementId` (prefix `MREQ-`). Table `material_requirements` (plural, as in the source).

**Joins**
- `MaterialRequirements.materialPlantId` -> `MaterialPlant.materialPlantId` (many demands per material-plant).

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `requirementId` | Unique requirement identifier | Citing the demand at risk |
| `materialPlantId` | The material-plant the demand is against | Joining to inventory and supply |
| `requirementType` | Origin of the demand: `ProductionOrder`, `SalesOrder` or `Forecast` | Committed or forecast |
| `requirementQuantity` | Quantity demanded | The projection |
| `requirementDate` | Date the material is needed | When the quantity leaves the balance |
| `priority` | `High`, `Medium` or `Low` | Which demand is protected first (BR-04) |
| `status` | `Open`, `PartiallyCovered` or `Covered` | Open demand is counted; Covered is already served |

**How to read it**
- Committed demand is `ProductionOrder` and `SalesOrder`. `Forecast` is shown but never counted and never a reason to spend (BR-05).
- Only `Open` and `PartiallyCovered` demand is counted. A `PartiallyCovered` requirement is counted at its full quantity because the data has no covered quantity (A12).
- Demand reduces the projected balance on its `requirementDate`.

**Pitfalls**
- Do not add forecast demand to the shortfall. It is listed as "not counted".
- A high-priority order dated later can be served after a lower-priority order dated earlier when stock is used in due-date order (A11). The briefing flags this.
