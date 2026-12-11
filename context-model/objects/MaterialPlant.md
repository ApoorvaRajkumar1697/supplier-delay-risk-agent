# MaterialPlant

**Meaning.** One material held at one plant. This is the unit that is checked, at risk or quiet. It carries the inventory state: how much is on hand, how much must be kept as a buffer, and when to reorder.

**Key.** `materialPlantId` (an opaque identifier; the ids in the data start with `MP-`). Table `material_plant`. The pair (`materialId`, `plantId`) is also unique.

**Joins**
- Demand: `MaterialRequirements.materialPlantId` -> `MaterialPlant.materialPlantId` (many demands per material-plant).
- Supply: `PurchaseDocumentLine.materialPlantId` -> `MaterialPlant.materialPlantId` (many inbound lines per material-plant).
- Requests to buy: `PurchaseRequirement.materialPlantId` -> `MaterialPlant.materialPlantId`.
- Approved vendors: `Vendor.approvedForMaterials` lists material-plant ids.
- Other plants holding the same material: other rows with the same `materialId` and a different `plantId`. This is how transfer sources are found.

**Attributes**
| Attribute | Meaning | Used for |
|---|---|---|
| `materialPlantId` | Unique material-plant identifier | Citing the material-plant as evidence |
| `materialId` | Material master number | Finding the same material at other plants |
| `materialDescription` | Human-readable material name | Showing a person which material |
| `plantId` | Plant identifier | Grouping by plant; a question about a plant covers all its material-plants |
| `plantName` | Plant location name | Showing a person which plant |
| `baseUnit` | Base unit of measure for every quantity of this material-plant | The unit shown with any quantity |
| `onHandQuantity` | Physical unrestricted stock as of the as-of date | The starting point of the projection |
| `safetyStock` | Minimum stock to maintain before coverage is considered at risk | Signal S2; the buffer a sender keeps (BR-08) |
| `reorderPoint` | Inventory level that triggers replenishment | Context only; not used to decide risk |
| `standardCost` | Standard unit cost in the dataset currency | Context only; not used to decide risk |

**How to read it**
- A plant holds several material-plants. A question about a plant is a question about each of them.
- Risk is assessed per material-plant, from on-hand stock, the demand against it and the inbound lines that supply it (see `glossary.md`, "projected balance").
- A material-plant is quiet when none of the three signals is raised.

**Pitfalls**
- `plantId` is a plant number, not a material-plant id. A bare number in a question may be a plant or a material number; look it up as each before deciding which is meant.
- The same material at another plant is a separate material-plant with its own stock, safety stock and demand.
