# Android 真机 USB 调试

适用于用户已授权的 Android 真机测试、截图和界面自动化。仅在这些操作需要持续亮屏时启用；普通只读 ADB 查询无需改动电源设置。用户明确要求测试熄屏、锁屏、后台保活、Doze 或耗电时，不启用常亮，或先恢复原值再测试。

## 测试期间保持亮屏

1. 从 `private/paths.md` 查找 ADB 路径，用 `adb devices -l` 确认目标设备及授权状态。后续设备命令始终带 `-s "<SERIAL>"`，不要操作默认设备。`unauthorized` 时请用户在手机上允许 USB 调试；锁屏时由用户解锁。
2. **修改前读取并记录原值**，把设备序列号、原值和待恢复事项写入目标项目的 `_ai_work/private/`，有 Git 仓库时先确认该目录已被忽略；跨工具调用或上下文切换后也能找到。原值须读取成功且为整数或 `null`，否则不要修改。同一任务、同一设备只备份一次；续跑时复用原记录，不要把临时值 `2` 覆盖为原值。

   ```powershell
   adb -s "<SERIAL>" shell settings get global stay_on_while_plugged_in
   ```

3. 保持 USB 连接与供电，启用 USB 供电时保持唤醒，再读回确认：

   ```powershell
   adb -s "<SERIAL>" shell svc power stayon usb
   adb -s "<SERIAL>" shell settings get global stay_on_while_plugged_in
   ```

   读回值应为 `2`。该设置防止 USB 供电期间因闲置自动休眠；它不会解锁手机，也不保证屏幕一直保持原亮度。不要为此关闭锁屏保护或修改密码，也不需要把屏幕超时时间改得很长。

4. 如果仍然熄屏，先检查供电状态和命令结果：

   ```powershell
   adb -s "<SERIAL>" shell dumpsys battery
   ```

   确认系统报告 `USB powered: true`，再检查是否有厂商省电策略或用户主动锁屏。无线 ADB 连接本身不代表 USB 供电；不要默认扩大为所有充电方式常亮。

## 收尾恢复

- 正常完成、取消或测试失败时，都恢复**修改前记录的值**。脚本尽量用 `try/finally` 安排恢复；设备已断开时保留待恢复记录并告知用户，重连同一设备后完成。
- 原值是数值时，按原样写回；不要一律设为 `0`，也不要一律执行 `svc power stayon false`。

  ```powershell
  adb -s "<SERIAL>" shell settings put global stay_on_while_plugged_in "<ORIGINAL_VALUE>"
  adb -s "<SERIAL>" shell settings get global stay_on_while_plugged_in
  ```

- 原值确实为 `null`（设置项不存在）时，删除本次创建的设置项，再读回确认；不要将字符串 `null` 写入设置值。

  ```powershell
  adb -s "<SERIAL>" shell settings delete global stay_on_while_plugged_in
  adb -s "<SERIAL>" shell settings get global stay_on_while_plugged_in
  ```

- 只有读回结果与原记录一致，才记录为已恢复。拔掉 USB 只会使当前供电条件不再满足，并不会自动清除这项持久设置。

依据：[AOSP 的 svc power 实现](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/cmds/svc/src/com/android/commands/svc/PowerCommand.java)及 [USB 供电标志定义](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/os/BatteryManager.java)。
