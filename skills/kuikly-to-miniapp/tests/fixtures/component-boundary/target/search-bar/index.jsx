/*
 * Kuikly 来源：tests/fixtures/component-boundary/SamplePage.kt -> SearchBar
 * 迁移职责：提供 preserve 边界组件的最小目标实现，供组件覆盖率和入口扫描脚本读取。
 */
import { View } from '@tarojs/components';

// 渲染说明：此样例只保留最小 JSX，重点是让校验脚本能看到稳定的组件入口。
export default function SearchBar() {
    return <View />;
}
