#import <Foundation/Foundation.h>

// Offline only. Compare one pair at source resolution and release it before
// inspecting the next state. The resident app never links this translation unit.
BOOL auditExpression(NSString *base, NSString *candidate, BOOL perch);
