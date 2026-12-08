const formatNumbers = (number: number, options?: Intl.NumberFormatOptions) => {
  const formatNumber = Intl.NumberFormat(navigator.language, options);
  return formatNumber.format(number);
};

export const formatCompactNumber = (number: number) => {
  const options: Intl.NumberFormatOptions =
    number >= 1000000
      ? {
          notation: 'compact',
          compactDisplay: 'long',
        }
      : {};

  return formatNumbers(number, options);
};

export default formatNumbers;
