/*
 * Kuikly 来源：tests/fixtures/component-boundary/SamplePage.kt -> FriendCard
 * 迁移职责：提供 preserve 边界组件的最小目标实现，供 compiled/JSX 覆盖率脚本校验。
 */
import { View } from '@tarojs/components';

// 渲染说明：此处保留独立组件入口，模拟迁移后仍由页面通过组件边界引用。
export default function FriendCard() {
    return <View />;
}
