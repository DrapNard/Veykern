/* SPDX-License-Identifier: Apache-2.0 */
/* Measure host-observed Vulkan synchronization latency, without WSI. */
#define _POSIX_C_SOURCE 200809L
#include <vulkan/vulkan.h>
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define CHECK(expr) do { \
    VkResult result = (expr); \
    if (result != VK_SUCCESS) { \
        fprintf(stderr, "%s: VkResult %d\n", #expr, (int)result); \
        exit(EXIT_FAILURE); \
    } \
} while (0)

static void require(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "%s\n", message);
        exit(EXIT_FAILURE);
    }
}

static uint64_t now_ns(void)
{
    struct timespec ts;
    require(clock_gettime(CLOCK_MONOTONIC, &ts) == 0, "clock_gettime failed");
    return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}

static int supports_extension(VkPhysicalDevice gpu, const char *name)
{
    uint32_t count = 0;
    CHECK(vkEnumerateDeviceExtensionProperties(gpu, NULL, &count, NULL));
    if (!count) return 0;
    VkExtensionProperties *extensions = calloc(count, sizeof(*extensions));
    require(extensions != NULL, "extension allocation failed");
    CHECK(vkEnumerateDeviceExtensionProperties(gpu, NULL, &count, extensions));
    int found = 0;
    for (uint32_t i = 0; i < count; ++i)
        if (strcmp(extensions[i].extensionName, name) == 0) found = 1;
    free(extensions);
    return found;
}

static void wait_sync_fd(int fd)
{
    /* Vulkan permits -1 as an already-signaled SYNC_FD. */
    if (fd == -1) return;
    require(fd >= 0, "invalid sync fd");
    struct pollfd pfd = { .fd = fd, .events = POLLIN };
    int result = poll(&pfd, 1, 2000);
    int saved_errno = errno;
    close(fd);
    if (result < 0) fprintf(stderr, "poll: %s\n", strerror(saved_errno));
    require(result == 1 && (pfd.revents & POLLIN) &&
            !(pfd.revents & (POLLERR | POLLNVAL)), "sync fd wait failed or timed out");
}

enum Mode { IDLE, FENCE, EXPORTABLE_WAIT, EXPORT_POLL };

static void measure(VkDevice device, VkQueue queue, enum Mode mode,
                    PFN_vkGetFenceFdKHR get_fd, unsigned samples)
{
    static const char *names[] = { "queue_idle", "fence", "exportable_wait", "export_poll" };
    VkExportFenceCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXPORT_FENCE_CREATE_INFO,
        .handleTypes = VK_EXTERNAL_FENCE_HANDLE_TYPE_SYNC_FD_BIT,
    };
    VkFenceCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO,
        .pNext = mode >= EXPORTABLE_WAIT ? &external : NULL,
    };
    VkFence fence = VK_NULL_HANDLE;
    if (mode != IDLE) CHECK(vkCreateFence(device, &create, NULL, &fence));
    VkSubmitInfo submit = { .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO };
    fprintf(stderr, "Measuring %s (%u samples, 10 warmups)\n", names[mode], samples);
    for (unsigned i = 0; i < samples + 10; ++i) {
        if (mode != IDLE) CHECK(vkResetFences(device, 1, &fence));
        uint64_t start = now_ns(), submitted = start, exported = start;
        if (mode == IDLE) {
            CHECK(vkQueueWaitIdle(queue));
        } else {
            CHECK(vkQueueSubmit(queue, 1, &submit, fence));
            submitted = now_ns();
            exported = submitted;
            if (mode == EXPORT_POLL) {
                VkFenceGetFdInfoKHR info = {
                    .sType = VK_STRUCTURE_TYPE_FENCE_GET_FD_INFO_KHR,
                    .fence = fence,
                    .handleType = VK_EXTERNAL_FENCE_HANDLE_TYPE_SYNC_FD_BIT,
                };
                int fd = -2;
                CHECK(get_fd(device, &info, &fd));
                exported = now_ns();
                wait_sync_fd(fd);
            } else {
                CHECK(vkWaitForFences(device, 1, &fence, VK_TRUE, UINT64_C(2000000000)));
            }
        }
        uint64_t end = now_ns();
        if (i >= 10)
            printf("%s,%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n",
                   names[mode], i - 10, submitted - start, exported - submitted,
                   end - exported, end - start);
    }
    CHECK(vkQueueWaitIdle(queue));
    if (fence != VK_NULL_HANDLE) vkDestroyFence(device, fence, NULL);
}

int main(int argc, char **argv)
{
    require(argc == 3, "usage: fences native|venus SAMPLES");
    int venus = strcmp(argv[1], "venus") == 0;
    require(venus || strcmp(argv[1], "native") == 0, "invalid driver mode");
    char *end = NULL;
    unsigned long requested = strtoul(argv[2], &end, 10);
    require(end != argv[2] && *end == '\0' && requested >= 20 && requested <= 10000,
            "samples must be 20..10000");
    setvbuf(stdout, NULL, _IOLBF, 0);
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "veykern-fences",
        .apiVersion = VK_API_VERSION_1_2,
    };
    VkInstanceCreateInfo ci = { .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                               .pApplicationInfo = &app };
    VkInstance instance;
    CHECK(vkCreateInstance(&ci, NULL, &instance));
    uint32_t count = 0;
    CHECK(vkEnumeratePhysicalDevices(instance, &count, NULL));
    require(count == 1, "select exactly one GPU with VK_DRIVER_FILES (or device selection)");
    VkPhysicalDevice gpu;
    CHECK(vkEnumeratePhysicalDevices(instance, &count, &gpu));
    VkPhysicalDeviceDriverProperties driver = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES,
    };
    VkPhysicalDeviceProperties2 props = { .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,
                                          .pNext = &driver };
    vkGetPhysicalDeviceProperties2(gpu, &props);
    require(props.properties.apiVersion >= VK_API_VERSION_1_2, "Vulkan 1.2 required");
    require(props.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU ||
            props.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU,
            "hardware GPU required");
    require((driver.driverID == VK_DRIVER_ID_MESA_VENUS) == venus, "unexpected driver");
    fprintf(stderr, "GPU: %s; driver: %s (%s); vendor=%04x device=%04x\n",
            props.properties.deviceName, driver.driverName, driver.driverInfo,
            props.properties.vendorID, props.properties.deviceID);

    uint32_t families = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &families, NULL);
    require(families > 0, "no queue families");
    VkQueueFamilyProperties *queues = calloc(families, sizeof(*queues));
    require(queues != NULL, "queue allocation failed");
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &families, queues);
    uint32_t family = 0;
    for (; family < families; ++family)
        if (queues[family].queueCount && (queues[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) break;
    free(queues);
    require(family < families, "no graphics queue");

    const char *extension = VK_KHR_EXTERNAL_FENCE_FD_EXTENSION_NAME;
    VkPhysicalDeviceExternalFenceInfo external_info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_FENCE_INFO,
        .handleType = VK_EXTERNAL_FENCE_HANDLE_TYPE_SYNC_FD_BIT,
    };
    VkExternalFenceProperties external_props = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_FENCE_PROPERTIES,
    };
    vkGetPhysicalDeviceExternalFenceProperties(gpu, &external_info, &external_props);
    int external_supported = supports_extension(gpu, extension) &&
        (external_props.externalFenceFeatures & VK_EXTERNAL_FENCE_FEATURE_EXPORTABLE_BIT);
    float priority = 1.0f;
    VkDeviceQueueCreateInfo qci = { .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = family, .queueCount = 1, .pQueuePriorities = &priority };
    VkDeviceCreateInfo dci = { .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1, .pQueueCreateInfos = &qci,
        .enabledExtensionCount = external_supported ? 1u : 0u,
        .ppEnabledExtensionNames = external_supported ? &extension : NULL };
    VkDevice device;
    CHECK(vkCreateDevice(gpu, &dci, NULL, &device));
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);
    puts("mode,sample,submit_ns,export_ns,wait_ns,total_ns");
    measure(device, queue, IDLE, NULL, (unsigned)requested);
    measure(device, queue, FENCE, NULL, (unsigned)requested);
    if (external_supported) {
        PFN_vkGetFenceFdKHR get_fd = (PFN_vkGetFenceFdKHR)vkGetDeviceProcAddr(device, "vkGetFenceFdKHR");
        require(get_fd != NULL, "missing vkGetFenceFdKHR");
        measure(device, queue, EXPORTABLE_WAIT, get_fd, (unsigned)requested);
        measure(device, queue, EXPORT_POLL, get_fd, (unsigned)requested);
    } else {
        fprintf(stderr, "SKIP: SYNC_FD fence export unsupported\n");
    }
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
    fprintf(stderr, "SUCCESS\n");
    return EXIT_SUCCESS;
}
