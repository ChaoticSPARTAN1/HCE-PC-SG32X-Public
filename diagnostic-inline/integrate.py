"""Record the compiler-only amalgamation without changing frozen source bytes."""
import hashlib
def integrate(snapshot):
 return {str(p.relative_to(snapshot)):{'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in [snapshot/'runtime/divide/divide.c',snapshot/'runtime/raster/raster.c',snapshot/'runtime/view/view.c']}
