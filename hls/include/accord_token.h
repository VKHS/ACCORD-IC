// The one thing the gate asks of the checker: is this grant's tag genuine? In hardware this is the
// wire from the checker to the GCT allocate port (assumption A2); the gate never sees the key.
#pragma once
#include "accord_types.h"

namespace accord {

bool checker_verify_token(const Grant& g);

}  // namespace accord
