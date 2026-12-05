import 'package:flutter/material.dart';

import 'tokens/colors.dart';
import 'tokens/radii.dart';
import 'tokens/spacing.dart';
import 'tokens/typography.dart';

ThemeData buildLightTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: ViraColors.accent,
    brightness: Brightness.light,
  );
  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.light,
    scaffoldBackgroundColor: ViraColors.surface,
    colorScheme: scheme.copyWith(
      primary: ViraColors.accent,
      surface: ViraColors.surfaceRaised,
      outline: ViraColors.line,
    ),
    textTheme: ViraTypography.text.apply(
      bodyColor: ViraColors.ink,
      displayColor: ViraColors.ink,
    ),
    dividerColor: ViraColors.line,
    cardTheme: CardThemeData(
      color: ViraColors.surfaceRaised,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(ViraRadii.md),
        side: const BorderSide(color: ViraColors.line),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: ViraColors.surfaceRaised,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(ViraRadii.sm),
        borderSide: const BorderSide(color: ViraColors.line),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(ViraRadii.sm),
        borderSide: const BorderSide(color: ViraColors.line),
      ),
      contentPadding: const EdgeInsets.symmetric(
        horizontal: ViraSpacing.sm,
        vertical: ViraSpacing.sm,
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(0, 44),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(ViraRadii.sm),
        ),
      ),
    ),
  );
}

ThemeData buildDarkTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: ViraColors.darkAccent,
    brightness: Brightness.dark,
  );
  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    scaffoldBackgroundColor: ViraColors.darkSurface,
    colorScheme: scheme.copyWith(
      primary: ViraColors.darkAccent,
      surface: ViraColors.darkRaised,
      outline: ViraColors.darkLine,
    ),
    textTheme: ViraTypography.text.apply(
      bodyColor: ViraColors.darkInk,
      displayColor: ViraColors.darkInk,
    ),
    dividerColor: ViraColors.darkLine,
    cardTheme: CardThemeData(
      color: ViraColors.darkRaised,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(ViraRadii.md),
        side: const BorderSide(color: ViraColors.darkLine),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: ViraColors.darkRaised,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(ViraRadii.sm),
        borderSide: const BorderSide(color: ViraColors.darkLine),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(ViraRadii.sm),
        borderSide: const BorderSide(color: ViraColors.darkLine),
      ),
      contentPadding: const EdgeInsets.symmetric(
        horizontal: ViraSpacing.sm,
        vertical: ViraSpacing.sm,
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(0, 44),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(ViraRadii.sm),
        ),
      ),
    ),
  );
}
