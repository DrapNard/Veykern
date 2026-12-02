# SPDX-License-Identifier: Apache-2.0
# Require both fields within a single Vulkan device block.
/^[[:space:]]*GPU[0-9]+:/ { in_device=1; venus=0; hardware=0 }
in_device && /driverID[[:space:]]*=[[:space:]]*DRIVER_ID_MESA_VENUS([[:space:]]|$)/ { venus=1 }
in_device && /deviceType[[:space:]]*=[[:space:]]*PHYSICAL_DEVICE_TYPE_(DISCRETE_GPU|INTEGRATED_GPU)([[:space:]]|$)/ { hardware=1 }
in_device && venus && hardware { found=1 }
END { exit !found }
