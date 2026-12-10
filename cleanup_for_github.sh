#!/bin/bash
# Cleanup script for GitHub push
# Run this before committing to remove temporary/debug files

echo "🧹 Cleaning up temporary and duplicate documentation..."

# Remove debug/development docs
rm -f FINAL_DIAGNOSIS.md
rm -f RECORDING_DEBUG_STATUS.md
rm -f RECORDING_FIX.md
rm -f RECORDING_FIX_SUMMARY.md
rm -f README_RECORDING_FIX.md
rm -f SOLUTION.md
rm -f NEXT_STEPS.md

# Remove Wayland intermediate docs (keep main 4)
rm -f WAYLAND_IMPLEMENTATION.md
rm -f WAYLAND_RECORDING_STATUS.md
rm -f WAYLAND_SUDO_FIX.md
rm -f WAYLAND_SUDO_IMPLEMENTATION.md
rm -f TEST_WAYLAND_RECORDING.md
rm -f TEST_RECORDING_NOW.md

# Remove redundant implementation docs
rm -f IMPLEMENTATION_COMPLETE.md
rm -f IMPLEMENTATION_PRIORITIES.md
rm -f READY_TO_PROCESS.md

# Remove IDE-specific directories
rm -rf .cursor/
rm -rf .claude/
rm -rf .superpowers/

# Optional: Remove old context docs (uncomment if you want)
# rm -f PCOS_AWI_Project_Context.md
# rm -f pcos_document.md

echo "✅ Cleanup complete!"
echo ""
echo "Files removed: ~264 KB of documentation"
echo "Directories removed: .cursor, .claude, .superpowers"
echo ""
echo "Essential documentation kept:"
echo "  - README.md, CONTRIBUTING.md, SETUP.md, START_HERE.md"
echo "  - ADVANCED_LLM_OPTIMIZATION.md"
echo "  - COMPLETE_SYSTEM_FLOW.md"
echo "  - PROCESSING_PIPELINE_EXPLAINED.md"
echo "  - SCREENSHOT_IMPLEMENTATION_GUIDE.md"
echo "  - IMPLEMENTATION_COMPLETE_GUIDE.md"
echo "  - OPTION_B_COMPLETE.md"
echo "  - READY_TO_USE.md"
echo "  - WAYLAND_* (4 main files)"
echo ""
echo "Next steps:"
echo "  git add -A"
echo "  git status  # Review what will be committed"
echo "  git commit -m 'v1: Complete LLM optimization implementation'"
echo "  git tag -a v1 -m 'Version 1: Complete LLM Optimization System'"
echo "  git push -f origin feature/delete-ai-monitor-naming"
echo "  git push origin v1"
